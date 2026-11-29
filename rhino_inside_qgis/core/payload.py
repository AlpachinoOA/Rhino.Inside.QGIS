"""The stored form of native geometry: compressed Rhino JSON.

A GeoPackage may come from someone else, so size is limited while decompressing.
"""
import zlib

FORMAT = "rhino-json-zlib/1"
LEVEL = 3  # level 6 took about twice the time for a slightly smaller result
MAX_BYTES = 100 * 1024 * 1024  # of uncompressed text, per object


class PayloadError(ValueError):
    pass


def pack(text: str, limit: int = MAX_BYTES) -> bytes:
    data = text.encode("utf-8")
    if len(data) > limit:
        raise PayloadError(f"the object is larger than {limit // (1024 * 1024)} MB")
    return zlib.compress(data, LEVEL)


class Packer:
    """pack() for many texts that start alike (the copies of one block): the shared
    start is compressed once and each text only adds its own end."""

    def __init__(self, start: str, limit: int = MAX_BYTES):
        data = start.encode("utf-8")
        self._limit, self._length = limit, len(data)
        self._compressor = zlib.compressobj(LEVEL)
        self._head = self._compressor.compress(data)

    def pack(self, end: str) -> bytes:
        data = end.encode("utf-8")
        if self._length + len(data) > self._limit:
            raise PayloadError(f"the object is larger than {self._limit // (1024 * 1024)} MB")
        compressor = self._compressor.copy()
        return self._head + compressor.compress(data) + compressor.flush()


def unpack(blob: bytes, form: str = FORMAT, limit: int = MAX_BYTES) -> str:
    if form != FORMAT:
        raise PayloadError(f"unknown geometry format '{form}'")
    decompressor = zlib.decompressobj()
    try:
        data = decompressor.decompress(bytes(blob), limit + 1)
        if len(data) > limit or decompressor.unconsumed_tail:
            raise PayloadError("the stored geometry exceeds the size limit")
        if not decompressor.eof:
            raise PayloadError("the stored geometry is truncated")
        return data.decode("utf-8")
    except (zlib.error, UnicodeDecodeError) as error:
        raise PayloadError(f"the stored geometry is damaged: {error}")
