import asyncio, os, subprocess, json, time
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from openai import OpenAI

BOT = "tdsiitmbot"
GROUP_ID = int(os.environ.get("P2_GROUP_ID", "0"))
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", "20700"))   # ~5h45m, then next run takes over
tg = TelegramClient(StringSession(os.environ["TG_SESSION"]),
                    int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])
llm = OpenAI(api_key=os.environ["LLM_API_KEY"], base_url=os.environ["LLM_BASE_URL"])
MODEL = os.environ["LLM_MODEL"]
WORK = os.path.abspath("work"); os.makedirs(WORK, exist_ok=True)
# Commands run WITHOUT your secrets in the environment, so an injected command can't leak them.
SAFE_ENV = {"PATH": os.environ["PATH"], "HOME": WORK, "LANG": "C.UTF-8"}

TOOLS = [{"type": "function", "function": {
    "name": "shell", "description": "Run a bash command in the work folder. Returns stdout+stderr.",
    "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}}, "required": ["cmd"]}}}]
SYSTEM = ("You are Nidhi's agent for timed IIT Madras TDS tasks. Use the shell tool to do the work, then "
          "VERIFY the result by checking it another way. Copy strings exactly from the task (use printf '%s', "
          "no trailing newline unless asked). Your final message must be ONLY the exact text to send, "
          "e.g. '/test_agent <hash>'. No explanation.")

def shell(cmd):
    try:
        r = subprocess.run(cmd, shell=True, cwd=WORK, env=SAFE_ENV,
                           capture_output=True, text=True, timeout=120)
        return (r.stdout + r.stderr)[-6000:] or "(no output)"
    except Exception as e:
        return f"error: {e}"

def solve(task):
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task}]
    for _ in range(20):
        for attempt in range(3):                       # free tier rate limits: wait and retry
            try:
                r = llm.chat.completions.create(model=MODEL, messages=msgs, tools=TOOLS)
                break
            except Exception as e:
                print("LLM error", e); time.sleep(20)
        else:
            return None
        m = r.choices[0].message
        msgs.append(m.model_dump(exclude_none=True))
        if not m.tool_calls:
            return (m.content or "").strip()
        for c in m.tool_calls:
            out = shell(json.loads(c.function.arguments)["cmd"])
            print("$", c.function.arguments, "\n", out[:500])
            msgs.append({"role": "tool", "tool_call_id": c.id, "content": out})

history = {}   # last task per chat, so a rejection can be retried with context

async def handle(chat, text, reply):
    if text.lower().startswith(("incorrect", "wrong", "try again")) and chat in history:
        text = f"Task:\n{history[chat]}\n\nYour answer was rejected:\n{text}\nFix it."
    else:
        history[chat] = text
    print("TASK:", text[:300])
    ans = await asyncio.to_thread(solve, text)
    print("ANSWER:", ans)
    if ans:
        await reply(ans)

@tg.on(events.NewMessage(from_users=BOT))
async def on_bot(ev):
    await handle("bot", ev.raw_text, lambda a: tg.send_message(BOT, a))

@tg.on(events.NewMessage(chats=GROUP_ID or None, func=lambda e: GROUP_ID != 0))
async def on_group(ev):
    bot = await tg.get_entity(BOT)
    if ev.sender_id == bot.id or "@tdsiitmbot" in ev.raw_text:   # ignore random students' messages
        await handle("group", ev.raw_text, ev.reply)

async def main():
    await tg.start()
    print("Agent online as", (await tg.get_me()).first_name)
    await asyncio.sleep(RUN_SECONDS)

asyncio.run(main())
