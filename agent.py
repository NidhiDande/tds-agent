import asyncio, os, subprocess, json, time, collections
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from openai import OpenAI

BOT = "tdsiitmbot"
GROUP_ID = int(os.environ.get("P2_GROUP_ID", "0") or 0)
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", "20700"))
tg = TelegramClient(StringSession(os.environ["TG_SESSION"]),
                    int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])
llm = OpenAI(api_key=os.environ["LLM_API_KEY"], base_url=os.environ["LLM_BASE_URL"])
MODEL = os.environ["LLM_MODEL"]
WORK = os.path.abspath("work"); os.makedirs(WORK, exist_ok=True)
SAFE_ENV = {"PATH": os.environ["PATH"], "HOME": WORK, "LANG": "C.UTF-8"}  # no secrets for commands

TOOLS = [{"type": "function", "function": {
    "name": "shell", "description": "Run a bash command in the work folder. Returns stdout+stderr.",
    "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}}, "required": ["cmd"]}}}]

SYSTEM = """You are Nidhi's agent for timed IIT Madras TDS Project 2 tasks on Telegram.
You see the recent chat with the bot (or group) and the bot's newest message, plus any buttons on it.
Decide what to do. Use the shell tool to do real work (run code, compute hashes, etc.) and VERIFY results.
Copy strings exactly (printf '%s' for no trailing newline).

Your FINAL message must be exactly ONE line in one of these forms:
  SEND: <exact text to send>
  CLICK: <exact button label>
  NONE
Rules:
- If the newest message is a menu, info, confirmation, score, or anything that is not asking you to do
  something, answer NONE. Never chat, never ask the bot questions, never explain.
- If a task needs a question to be opened from a menu first, CLICK the right button.
- If the bot says your answer was wrong, fix it and SEND the corrected answer.
- If you are unsure, answer NONE. Sending junk is worse than doing nothing."""

def shell(cmd):
    try:
        r = subprocess.run(cmd, shell=True, cwd=WORK, env=SAFE_ENV,
                           capture_output=True, text=True, timeout=120)
        return (r.stdout + r.stderr)[-6000:] or "(no output)"
    except Exception as e:
        return f"error: {e}"

def solve(context):
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": context}]
    for _ in range(20):
        for _try in range(3):
            try:
                r = llm.chat.completions.create(model=MODEL, messages=msgs, tools=TOOLS)
                break
            except Exception as e:
                print("LLM error", e, flush=True); time.sleep(20)
        else:
            return "NONE"
        m = r.choices[0].message
        msgs.append(m.model_dump(exclude_none=True))
        if not m.tool_calls:
            return (m.content or "NONE").strip()
        for c in m.tool_calls:
            try:
                cmd = json.loads(c.function.arguments)["cmd"]
            except Exception:
                cmd = "echo bad arguments"
            out = shell(cmd)
            print("$", cmd, "\n", out[:500], flush=True)
            msgs.append({"role": "tool", "tool_call_id": c.id, "content": out})
    return "NONE"

recent = collections.defaultdict(lambda: collections.deque(maxlen=12))  # chat log per chat
actions = collections.defaultdict(lambda: collections.deque(maxlen=50)) # timestamps of our actions
lock = asyncio.Lock()

def button_labels(msg):
    return [b.text for row in (msg.buttons or []) for b in row]

async def handle(key, ev):
    msg = ev.message
    labels = button_labels(msg)
    recent[key].append(f"BOT: {msg.raw_text}" + (f"  [buttons: {labels}]" if labels else ""))
    # Loop guard: at most 5 actions per 3 minutes per chat
    now = time.time()
    if sum(1 for t in actions[key] if now - t < 180) >= 5:
        print("Loop guard: skipping", flush=True); return
    context = "Recent chat (oldest first):\n" + "\n".join(recent[key]) + \
              f"\n\nNEWEST bot message:\n{msg.raw_text}\nButtons on it: {labels or 'none'}"
    async with lock:
        decision = await asyncio.to_thread(solve, context)
    decision = decision.splitlines()[-1].strip() if decision else "NONE"
    print("DECISION:", decision, flush=True)
    if decision.upper().startswith("CLICK:"):
        label = decision[6:].strip()
        if label in labels:
            await msg.click(text=label)
            recent[key].append(f"ME: [clicked {label}]"); actions[key].append(now)
        else:
            print("Button not found:", label, flush=True)
    elif decision.upper().startswith("SEND:"):
        text = decision[5:].strip()
        if text:
            if key == "bot":
                await tg.send_message(BOT, text)
            else:
                await ev.reply(text)
            recent[key].append(f"ME: {text}"); actions[key].append(now)

@tg.on(events.NewMessage(from_users=BOT))
async def on_bot(ev):
    if ev.is_private:
        await handle("bot", ev)

@tg.on(events.MessageEdited(from_users=BOT))
async def on_bot_edit(ev):            # bots often edit a message after a button press
    if ev.is_private:
        await handle("bot", ev)

@tg.on(events.NewMessage(outgoing=True))
async def on_mine(ev):                # remember what YOU send from your phone, as context
    if ev.is_private and ev.chat_id == (await tg.get_entity(BOT)).id:
        recent["bot"].append(f"ME: {ev.raw_text}")

if GROUP_ID:
    @tg.on(events.NewMessage(chats=GROUP_ID))
    async def on_group(ev):
        bot = await tg.get_entity(BOT)
        if ev.sender_id == bot.id or "@tdsiitmbot" in ev.raw_text:
            await handle("group", ev)

async def main():
    await tg.connect()
    if not await tg.is_user_authorized():
        raise SystemExit("TG_SESSION is not logged in. Make a new session string and update the secret.")
    print("Agent online as", (await tg.get_me()).first_name, flush=True)
    await asyncio.sleep(RUN_SECONDS)

asyncio.run(main())
