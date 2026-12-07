import asyncio, json, websockets, sys
async def main():
    async with websockets.connect("ws://127.0.0.1:8000/api/v1/ws/chat", proxy=None) as ws:
        await ws.send(json.dumps({"id":"j","version":2,"type":"join_session","session_id":"probe1","last_event_id":None}))
        await ws.send(json.dumps({"id":"c","version":2,"type":"chat","session_id":"probe1","message":"Write hello","model_id":"builtin"}))
        while True:
            f = json.loads(await asyncio.wait_for(ws.recv(), 30))
            d=f.get("data",{}); d={k:v for k,v in d.items() if k not in("timestamp","ts_ms")}
            print(f["type"], f.get("event",""), json.dumps(d)[:260])
            if f["type"]=="stream_end": break
asyncio.run(main())
