# Run ONCE on your own laptop. Prints a session string -> paste it into a GitHub secret. Never share it.
from telethon.sync import TelegramClient
from telethon.sessions import StringSession
api_id = int(input("api_id: ")); api_hash = input("api_hash: ")
with TelegramClient(StringSession(), api_id, api_hash) as c:
    print("\nTG_SESSION =\n" + c.session.save())
    for d in c.iter_dialogs(limit=50):
        print(d.id, d.name)          # find your P2 group id here
