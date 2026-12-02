"""Optional ephemeral Zstandard frames; never a persisted storage format.

Python 3.14's optional standard-library module is used only when available.
No package installation or runtime discovery outside the interpreter occurs.
"""
try:
    from compression import zstd as _zstd
except ImportError:
    _zstd=None

COMPRESSED_CODECS=('zlib','zstd')
_MAX_RAW=8*1024*1024


def preferred_codec():return 'zstd' if _zstd is not None else 'zlib'


def _dictionary(value):
    if type(value) is not bytes or len(value)>32768:raise ValueError('Use a bounded immutable dictionary.')
    if _zstd is None:raise ValueError('Optional Zstandard support is unavailable.')
    return _zstd.ZstdDict(value,is_raw=True) if value else None


def zstd_template(dictionary):
    zd=_dictionary(dictionary)
    return _zstd.ZstdCompressor(zstd_dict=zd,options={
        _zstd.CompressionParameter.compression_level:1,
        _zstd.CompressionParameter.window_log:23,
        _zstd.CompressionParameter.checksum_flag:1})


def zstd_compress(data,dictionary,*,template=None):
    if type(data) is not bytes or not 2<=len(data)<=_MAX_RAW:raise ValueError('Use a bounded raw result block.')
    compressor=zstd_template(dictionary) if template is None else template
    compressor.set_pledged_input_size(len(data))
    # Each frame is independent; a subsequent call cannot reference body bytes
    # from a preceding frame. Checksums remain enabled on every frame.
    return compressor.compress(data,mode=compressor.FLUSH_FRAME)


def zstd_decompress(data,dictionary,expected):
    if type(data) is not bytes or type(expected) is not int or not 2<=expected<=_MAX_RAW:
        raise ValueError('Use a bounded immutable result frame.')
    # Zstandard frame descriptor bit 2 requires a content checksum:
    # https://github.com/facebook/zstd/blob/dev/doc/zstd_compression_format.md#frame_header_descriptor
    # Skippable frames and checksum-free frames are not our cache format.
    if len(data)<5 or data[:4]!=b'\x28\xb5\x2f\xfd' or not data[4]&4:
        raise ValueError('A checksummed Zstandard frame is required.')
    zd=_dictionary(dictionary)
    try:
        decoder=_zstd.ZstdDecompressor(zstd_dict=zd,options={_zstd.DecompressionParameter.window_log_max:23})
        raw=decoder.decompress(data,max_length=expected+1)
        if len(raw)!=expected or not decoder.eof or decoder.unused_data:
            raise ValueError('Incomplete or trailing result frame.')
        return raw
    except (_zstd.ZstdError,EOFError):
        raise ValueError('Invalid result frame.') from None
