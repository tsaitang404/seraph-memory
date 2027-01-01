"""Independent model metadata and bounded HTTP adapters. No implicit credentials."""
import http.client
import ipaddress
import json
import math
import re
from urllib.parse import urlsplit
import urllib.request
import urllib.error
from .core import fail, revision, text, encode
from .model_stream import read_completed_response


def validate_configuration(value):
    if not isinstance(value,dict) or set(value)!={'language','embedding'}:
        fail('INPUT_INVALID','Language and embedding configurations are required.')
    value=json.loads(encode(value))
    common={'endpoint','model','auth','credential_ref','timeout'}
    for purpose, config in value.items():
        extra={'protocol','temperature','max_output'} if purpose=='language' else {'dimensions','batch_size'}
        if not isinstance(config,dict) or set(config)!=common|extra:
            fail('INPUT_INVALID','Unknown or missing model configuration fields.')
        endpoint=text(config['endpoint'],'endpoint',500).rstrip('/')
        try:
            url=urlsplit(endpoint)
            port=url.port
            local=url.hostname=='localhost' or ipaddress.ip_address(url.hostname).is_loopback
        except ValueError:
            local=False
            try: url=urlsplit(endpoint);port=url.port
            except ValueError: fail('INPUT_INVALID','Invalid model endpoint.')
        if (url.scheme not in ('http','https') or not url.hostname or (url.scheme=='http' and not local)
                or url.username is not None or url.password is not None or url.query or url.fragment
                or re.search(r'[\s\\\x00-\x1f]',endpoint)):
            fail('INPUT_INVALID','Model endpoint requires HTTPS, or loopback HTTP, without credentials or query.')
        config['endpoint']=endpoint
        config['model']=text(config['model'],'model',200)
        if any(c in config['model'] for c in '\r\n'): fail('INPUT_INVALID','Invalid model name.')
        if config['auth'] not in ('bearer','none') or not isinstance(config['credential_ref'],str):
            fail('INPUT_INVALID','Invalid model authentication metadata.')
        if config['auth']=='bearer' and not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9/_-]{0,120}',config['credential_ref']):
            fail('INPUT_INVALID','A credential reference is required; never provide an API key.')
        if config['auth']=='none' and config['credential_ref']:
            fail('INPUT_INVALID','Unauthenticated models must not contain credential metadata.')
        if type(config['timeout']) is not int or not 1<=config['timeout']<=300:
            fail('INPUT_INVALID','Model timeout must be 1 to 300 seconds.')
        if purpose=='language':
            if config['protocol'] not in ('chat-completions','responses','codex-responses'):
                fail('INPUT_INVALID','Unsupported language model protocol.')
            temperature=config['temperature']
            if temperature is not None and (type(temperature) not in (int,float) or not math.isfinite(temperature) or not 0<=temperature<=2):
                fail('INPUT_INVALID','Temperature must be null or finite 0 to 2.')
            if type(config['max_output']) is not int or not 1<=config['max_output']<=131072:
                fail('INPUT_INVALID','Invalid model output budget.')
        else:
            if type(config['dimensions']) is not int or not 1<=config['dimensions']<=65536 or type(config['batch_size']) is not int or not 1<=config['batch_size']<=128:
                fail('INPUT_INVALID','Invalid embedding dimensions or batch size.')
    return value


class ModelConfiguration:
    def __init__(self, store): self.store=store

    def _get(self, scope):
        row=self.store.db.execute('SELECT c.* FROM model_configuration_heads h JOIN model_configurations c ON c.scope_id=h.scope_id AND c.revision=h.revision WHERE h.scope_id=?',(scope,)).fetchone()
        return {'revision':row['revision'],'embedding_generation':row['embedding_generation'],'values':json.loads(row['config_json'])} if row else {'revision':0,'embedding_generation':0,'values':None}

    def get(self, session, scope_id):
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            return self._get(scope_id)

    def configure(self, session, scope_id, *, values, expected_revision, reason, operation_id):
        values=validate_configuration(values); revision(expected_revision,zero=True); reason=text(reason,'reason',2000)
        payload=dict(values=values,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def action():
                old=self._get(scope_id)
                if old['revision']!=expected_revision: fail('REVISION_CONFLICT','Model configuration changed.')
                old_space=None if old['values'] is None else {k:old['values']['embedding'][k] for k in ('endpoint','model','dimensions')}
                new_space={k:values['embedding'][k] for k in ('endpoint','model','dimensions')}
                generation=old['embedding_generation']+(old_space!=new_space)
                rev=expected_revision+1
                self.store.db.execute('INSERT INTO model_configurations VALUES (?,?,?,?,?,?,?,?)',(scope_id,rev,generation,encode(values),session.principal_id,operation_id,reason,self.store.clock()))
                self.store.db.execute('INSERT INTO model_configuration_heads VALUES (?,?) ON CONFLICT(scope_id) DO UPDATE SET revision=excluded.revision',(scope_id,rev))
                self.store._event(scope_id,'model_configuration',scope_id,rev,'model.configuration_changed',operation_id)
                return self._get(scope_id)
            return self.store._command(session,scope_id,'write',operation_id,'model.configure',payload,action)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None


def strict_json(raw):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result: raise ValueError('Duplicate response key')
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))


class ModelTransport:
    def __init__(self, *, enabled=False, resolve_secret=None):
        if type(enabled) is not bool or (resolve_secret is not None and not callable(resolve_secret)):
            raise ValueError('Explicit execution flag and credential resolver are required')
        self.enabled=enabled
        self.resolve_secret=resolve_secret
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())

    def _post(self, config, path, payload):
        if not self.enabled: fail('MODEL_DISABLED','Model network execution is disabled.')
        stream=payload.get('stream') is True
        headers={'Content-Type':'application/json','Accept':'text/event-stream' if stream else 'application/json'}
        if config['auth']=='bearer':
            if self.resolve_secret is None: fail('MODEL_CREDENTIAL_UNAVAILABLE','Model credential reference is unresolved.')
            try: secret=self.resolve_secret(config['credential_ref'])
            except Exception: fail('MODEL_CREDENTIAL_UNAVAILABLE','Model credential reference is unresolved.')
            if not isinstance(secret,str) or not secret or not secret.isascii() or any(c.isspace() for c in secret):
                fail('MODEL_CREDENTIAL_UNAVAILABLE','Model credential reference is unresolved.')
            headers['Authorization']='Bearer '+secret
        body=encode(payload).encode()
        if len(body)>1048576: fail('MODEL_INPUT_LIMIT','Model request exceeds the configured byte limit.')
        request=urllib.request.Request(config['endpoint']+path,data=body,headers=headers,method='POST')
        try:
            with self.opener.open(request,timeout=config['timeout']) as response:
                if stream:
                    if response.headers.get_content_type()!='text/event-stream': fail('MODEL_RESPONSE_INVALID','Expected model event stream.')
                    return read_completed_response(response,timeout=config['timeout'],decode=strict_json)
                raw=response.read(4194305)
                if len(raw)>4194304: fail('MODEL_RESPONSE_LIMIT','Model response is too large.')
                if response.headers.get_content_type()!='application/json': fail('MODEL_RESPONSE_INVALID','Expected JSON model response.')
                return strict_json(raw)
        except urllib.error.HTTPError as exc:
            code=exc.code;exc.close()
            fail('MODEL_RATE_LIMIT' if code==429 else 'MODEL_HTTP_ERROR','Model provider rejected the request.')
        except (OSError,http.client.HTTPException,urllib.error.URLError): fail('MODEL_UNAVAILABLE','Model provider is unavailable.')
        except (ValueError,UnicodeError): fail('MODEL_RESPONSE_INVALID','Malformed model response.')

    def language(self, values, *, instructions, content):
        config=validate_configuration(values)['language']
        if not isinstance(instructions,str) or not instructions.strip() or not isinstance(content,str) or not content.strip():
            fail('INPUT_INVALID','Nonempty instructions and source content are required.')
        if config['protocol'] in ('responses','codex-responses'):
            payload={'model':config['model'],'instructions':instructions,'input':content,'max_output_tokens':config['max_output'],'store':False,'stream':False}
            if config['protocol']=='codex-responses':
                payload['input']=[{'role':'user','content':[{'type':'input_text','text':content}]}]
                payload['stream']=True
            path='/responses'
        else:
            payload={'model':config['model'],'messages':[{'role':'system','content':instructions},{'role':'user','content':content}],
                     'max_completion_tokens':config['max_output'],'stream':False}
            path='/chat/completions'
        if config['temperature'] is not None: payload['temperature']=config['temperature']
        data=self._post(config,path,payload)
        try:
            if config['protocol'] in ('responses','codex-responses'):
                if data['status']!='completed': raise ValueError()
                pieces=[]
                for item in data['output']:
                    if item.get('type') not in ('message','reasoning'): raise ValueError()
                    if item.get('type')=='message':
                        if config['protocol']=='codex-responses' and item.get('status')!='completed': raise ValueError()
                        for part in item['content']:
                            if part.get('type')=='refusal': fail('MODEL_REFUSAL','Model declined the task.')
                            if config['protocol']=='codex-responses' and part.get('type')!='output_text': raise ValueError()
                            if part.get('type')=='output_text': pieces.append(part['text'])
                result='\n'.join(pieces)
            else:
                if len(data['choices'])!=1 or data['choices'][0]['finish_reason']!='stop': raise ValueError()
                message=data['choices'][0]['message']
                if message.get('refusal'): fail('MODEL_REFUSAL','Model declined the task.')
                if message.get('tool_calls'): raise ValueError()
                result=message['content']
            if not isinstance(result,str) or not result.strip(): raise ValueError()
            return result
        except (KeyError,IndexError,AttributeError,TypeError,ValueError,OverflowError): fail('MODEL_RESPONSE_INVALID','Incomplete language model output.')

    def embedding(self, values, *, texts):
        config=validate_configuration(values)['embedding']
        if not isinstance(texts,list) or not 1<=len(texts)<=config['batch_size'] or any(not isinstance(t,str) or not t.strip() for t in texts):
            fail('INPUT_INVALID','Invalid embedding input batch.')
        # Dimensions is a validation contract, not a claim that this provider can resize vectors.
        data=self._post(config,'/embeddings',{'model':config['model'],'input':texts,'encoding_format':'float'})
        try:
            if data.get('model') != config['model']: raise ValueError()
            rows=data['data']
            if not isinstance(rows,list) or len(rows)!=len(texts): raise ValueError()
            vectors={}
            for row in rows:
                index=row['index']; vector=row['embedding']
                if type(index) is not int or not 0<=index<len(texts) or index in vectors: raise ValueError()
                if not isinstance(vector,list) or len(vector)!=config['dimensions'] or any(type(v) not in (int,float) or not math.isfinite(v) for v in vector): raise ValueError()
                if not any(vector): raise ValueError()
                vectors[index]=vector
            return [vectors[i] for i in range(len(texts))]
        except (KeyError,IndexError,AttributeError,TypeError,ValueError,OverflowError): fail('MODEL_RESPONSE_INVALID','Embedding count, index or dimensions do not match configuration.')


def configuration_schema():
    common={'endpoint':{'type':'string','description':'HTTPS provider base URL, or loopback HTTP for local inference; no query or credentials.'},
            'model':{'type':'string','minLength':1,'maxLength':200},'auth':{'enum':['bearer','none']},
            'credential_ref':{'type':'string','description':'secret:// reference only; empty for auth none. Never an API key.'},
            'timeout':{'type':'integer','minimum':1,'maximum':300}}
    language={**common,'protocol':{'enum':['chat-completions','responses','codex-responses']},
              'temperature':{'type':['number','null'],'minimum':0,'maximum':2},
              'max_output':{'type':'integer','minimum':1,'maximum':131072}}
    embedding={**common,'dimensions':{'type':'integer','minimum':1,'maximum':65536},
               'batch_size':{'type':'integer','minimum':1,'maximum':128}}
    return {'type':'object','properties':{name:{'type':'object','properties':fields,'required':list(fields),'additionalProperties':False}
            for name,fields in [('language',language),('embedding',embedding)]},'required':['language','embedding'],'additionalProperties':False}
