import asyncio
from contextlib import suppress

import pytest

from rioabierto.p2p.transport import MAX_FRAME_BYTES, Message, send_message, start_listener


HOST = "127.0.0.1"


def test_peers_exchange_messages_in_both_directions():
    async def exchange():
        station_messages = asyncio.Queue()
        validator_messages = asyncio.Queue()
        async with await start_listener(HOST, 0, station_messages.put) as station:
            async with await start_listener(HOST, 0, validator_messages.put) as validator:
                reading = Message("READING", "S5", {"seq": 96, "note": "medición\nverificada"})
                vote = Message("VOTE", "N1", {"height": 8})

                await send_message(HOST, validator.sockets[0].getsockname()[1], reading)
                assert await asyncio.wait_for(validator_messages.get(), timeout=2) == reading

                await send_message(HOST, station.sockets[0].getsockname()[1], vote)
                assert await asyncio.wait_for(station_messages.get(), timeout=2) == vote

    asyncio.run(exchange())


@pytest.mark.parametrize("frame", [
    b"{bad json}\n",
    b'{"type":"READING","sender":"S5"}\n',
    b'{"type":"READING","sender":"S5","payload":[]}\n',
    b'{"type":"READING","sender":"S5","payload":{"ph":NaN}}\n',
    b'{"type":"READING","sender":"S5","payload":{"ph":1e999}}\n',
    b'{"type":"READING","sender":"\xff","payload":{}}\n',
    b'{"type":"READING","sender":"S5","payload":{}}',
    b"",
])
def test_listener_discards_invalid_or_incomplete_frames(frame):
    async def exchange():
        messages = asyncio.Queue()
        async with await start_listener(HOST, 0, messages.put, timeout=0.25) as server:
            port = server.sockets[0].getsockname()[1]
            reader, writer = await asyncio.open_connection(HOST, port)
            try:
                writer.write(frame)
                await writer.drain()
                if writer.can_write_eof():
                    writer.write_eof()
                assert await asyncio.wait_for(reader.read(), timeout=2) == b""
            finally:
                writer.close()
                with suppress(ConnectionError):
                    await writer.wait_closed()

            valid = Message("VOTE", "N1", {"height": 1})
            await send_message(HOST, port, valid)
            assert await asyncio.wait_for(messages.get(), timeout=2) == valid
            assert messages.empty()

    asyncio.run(exchange())


def test_sender_rejects_overlong_frame_before_connecting():
    message = Message("READING", "S5", {"text": "x" * MAX_FRAME_BYTES})
    with pytest.raises(ValueError, match="tamaño máximo"):
        asyncio.run(send_message(HOST, 0, message))
