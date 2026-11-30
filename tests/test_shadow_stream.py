"""Only local synthetic bytes; no SSH or real memory transfer."""
import hashlib,importlib.util,io,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('shadow_stream',ROOT/'scripts/shadow_stream.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class StreamTests(unittest.TestCase):
    def setUp(self):
        scratch=ROOT/'artifacts/transfer-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.data=b'Synthetic shadow bytes.'*2000
    def receive(self,data=None,digest=None):
        return module.receive_copy(io.BytesIO(self.data if data is None else data),cache_root=self.root,
            expected_size=len(self.data),expected_sha256=digest or hashlib.sha256(self.data).hexdigest(),context={'fixture':True})
    def test_exact_binary_copy_and_cleanup(self):
        owned=self.receive();self.assertEqual(owned['database'].read_bytes(),self.data)
        self.assertEqual(owned['database'].stat().st_mode&0o777,0o600)
        module.cleanup_owned_copy(owned);self.assertFalse(owned['directory'].exists())
    def test_short_long_and_wrong_digest_never_publish_or_leave_partial(self):
        for data,digest in [(self.data[:-1],None),(self.data+b'!',None),(self.data,'0'*64)]:
            with self.assertRaises(ValueError):self.receive(data,digest)
            self.assertFalse((self.root/'real-shadow').exists())
    def test_existing_directory_or_symlink_is_preserved(self):
        target=self.root/'real-shadow';target.mkdir(mode=0o700);victim=target/'preserve';victim.write_bytes(b'preserve')
        with self.assertRaises(FileExistsError):self.receive()
        self.assertEqual(victim.read_bytes(),b'preserve');victim.unlink();target.rmdir()
        elsewhere=self.root/'elsewhere';elsewhere.mkdir();victim=elsewhere/'preserve';victim.write_bytes(b'preserve');target.symlink_to(elsewhere)
        with self.assertRaises(FileExistsError):self.receive()
        self.assertEqual(victim.read_bytes(),b'preserve')
    def test_unknown_files_and_external_hardlinks_block_cleanup(self):
        owned=self.receive();other=owned['directory']/'preserve';other.write_bytes(b'preserve')
        with self.assertRaises(ValueError):module.cleanup_owned_copy(owned)
        self.assertEqual(other.read_bytes(),b'preserve');other.unlink()
        import os
        external=self.root/'external';os.link(owned['database'],external)
        with self.assertRaises(ValueError):module.cleanup_owned_copy(owned)
        self.assertEqual(external.read_bytes(),self.data);external.unlink();module.cleanup_owned_copy(owned)
