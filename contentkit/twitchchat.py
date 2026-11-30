"""Read a Twitch channel's chat anonymously (public IRC, read-only) into a JSON-lines file.

    python -m contentkit.twitchchat <channel> <out.jsonl>

Each line: {"twitch": [epoch_seconds, "message text"]}. Twitch allows anonymous read-only
chat with a "justinfan" nick; nothing is ever sent to the channel.
"""
import json
import random
import socket
import sys
import time


def run(channel, out_path):
    channel = channel.lower().lstrip("#")
    while True:
        try:
            s = socket.create_connection(("irc.chat.twitch.tv", 6667), timeout=300)
            s.sendall(f"NICK justinfan{random.randint(10000, 99999)}\r\nJOIN #{channel}\r\n".encode())
            buf = b""
            with open(out_path, "a", encoding="utf-8") as out:
                while True:
                    data = s.recv(65536)
                    if not data:
                        break
                    buf += data
                    *lines, buf = buf.split(b"\r\n")
                    for raw in lines:
                        line = raw.decode(errors="replace")
                        if line.startswith("PING"):
                            s.sendall(b"PONG :tmi.twitch.tv\r\n")
                        elif " PRIVMSG #" in line:
                            text = line.split(" :", 2)[-1] if line.count(" :") >= 1 else ""
                            text = line.split(f"PRIVMSG #{channel} :", 1)[-1]
                            out.write(json.dumps({"twitch": [time.time(), text]}, ensure_ascii=False) + "\n")
                    out.flush()
        except OSError:
            pass
        time.sleep(5)   # reconnect


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2])
