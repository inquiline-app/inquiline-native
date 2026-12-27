# SPDX-License-Identifier: MIT
"""Opens a URL the way browsers do: IPv6 and IPv4 are tried a quarter of a second apart and the first to answer is used
(RFC 8305, asyncio's own implementation). Plain urllib waits a full timeout for every IPv6 address first, which looks
like a frozen installation on a home line whose IPv6 is broken."""
import asyncio, http.client, urllib.request

def connect(address, timeout=60, source_address=None):
    async def first():
        transport, _ = await asyncio.wait_for(asyncio.get_running_loop().create_connection(
            asyncio.Protocol, *address, happy_eyeballs_delay=0.25, interleave=1), timeout)
        transport.pause_reading()
        s = transport.get_extra_info("socket").dup()
        transport.abort()
        return s
    try:
        s = asyncio.run(first())
    except asyncio.TimeoutError:
        raise TimeoutError(f"no answer from {address[0]}") from None
    s.settimeout(timeout)
    return s

class _HTTP(http.client.HTTPConnection):
    def __init__(self, *a, **k):
        super().__init__(*a, **k); self._create_connection = connect

class _HTTPS(http.client.HTTPSConnection):
    def __init__(self, *a, **k):
        super().__init__(*a, **k); self._create_connection = connect

class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTP, req)

class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPS, req, context=self._context)

_opener = urllib.request.build_opener(_HTTPHandler, _HTTPSHandler)

def urlopen(request, timeout=60):
    return _opener.open(request, timeout=timeout)
