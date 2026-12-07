#!/usr/bin/env python3
"""Build qa/share-fixture.json from the raw share-page events.

Raw input: the response of
  GET https://api.manus.im/api/chat/getSessionView?sessionId=lR2i9COtWc3esId2bPF0B0&type=shared&layout=events
captured 2026-12-07 06:25 KST by /workspace/work/manus-clone-v0.2/qa-tools/capture-net.js
(kept verbatim next to this script as ../share-fixture-raw.json).

Output: events in the clone's WebSocket v2 `event` shape (frontend/API_CONTRACT.md) so the demo stream
(?demo=1, frontend/src/stores/ws.js) can replay the *same* task the public share page shows. Nothing in
frontend/src is touched here — this only writes the data file.

Usage: python3 qa/tools/build-share-fixture.py
"""
import json, os, re, datetime

QA = os.path.join(os.path.dirname(__file__), '..')
RAW = os.path.join(QA, 'share-fixture-raw.json')
OUT = os.path.join(QA, 'share-fixture.json')

STEP_IDS = {
    'UGTyepo1hKicUB6wnlDaRH': '1',
    '751vzcCwDQPMPQak5MnRfb': '2',
    'KFJGxtGZBa7Gp7nk29bJqB': '3',
    'GZJciw70OKSIBRPyCaWdQK': '4',
}
STATUS = {'doing': 'running', 'done': 'completed', 'todo': 'pending'}
ASSET = {
    'sentiment_report.md': 'qa/share-fixture-assets/sentiment_report.md',
    'reddit_data.md': 'qa/share-fixture-assets/reddit_data.md',
    'reddit_data_complete.md': 'qa/share-fixture-assets/reddit_data_complete.md',
    'sentiment_dashboard.png': 'qa/share-fixture-assets/sentiment_dashboard.png',
    'theme_author_analysis.png': 'qa/share-fixture-assets/theme_author_analysis.png',
}

def main():
    raw = json.load(open(RAW))
    data = raw['data']
    evs = data['turns'][0]['events']
    t0 = evs[0]['timestamp']

    events = []
    final_status = [None, None]
    plan_state = []          # last known plan snapshot
    step_cur = {}            # id -> status

    def add(ev, d, ts):
        events.append({'event': ev, 'data': d, 't_ms': ts - t0})

    def plan_event(ts):
        add('plan', {'steps': [{'id': STEP_IDS.get(s['stepId'], s['stepId']), 'description': s['title'],
                                'status': STATUS.get(s['status'], s['status']),
                                'result': 'ok' if s['status'] == 'done' else None}
                               for s in plan_state]}, ts)

    add('title', {'title': data['sessionMeta']['sharedSession']['title']}, t0)
    for e in evs:
        ty, ts = e['type'], e['timestamp']
        if ty == 'chat' and e['sender'] == 'user':
            add('message', {'role': 'user', 'content': e['content']}, ts)
        elif ty == 'statusUpdate':
            st = {'running': 'running', 'waiting': 'waiting', 'stopped': 'completed', 'error': 'error'}.get(e['agentStatus'], e['agentStatus'])
            if st == 'completed':
                final_status[0] = ts      # keep the terminal status right before `done`
            else:
                add('status_update', {'agent_status': st}, ts)
        elif ty == 'liveStatus':
            add('thinking', {'step_id': None, 'text': e.get('text', 'Thinking')}, ts)
        elif ty == 'sandboxUpdate':
            # the trailing "stopped" update is stamped at page-load time, not at run time — teardown noise, skipped
            if e.get('status') != 'stopped':
                add('sandbox', {'state': e.get('status'), 'mode': 'kubernetes'}, ts)
        elif ty == 'taskModeChanged':
            add('model_selected', {'model': 'manus-2.0-max'}, ts)
        elif ty == 'planUpdate':
            new = [{'stepId': k, 'title': v['title'], 'status': v['status'], 'startedAt': v.get('startedAt'), 'endAt': v.get('endAt')} for k, v in zip(STEP_IDS.keys(), e['tasks'])]
            plan_state = new
            plan_event(ts)
            for s in new:
                sid, st = STEP_IDS[s['stepId']], STATUS[s['status']]
                if st == 'pending':
                    continue
                if step_cur.get(sid) != st:
                    step_cur[sid] = st
                    d = {'id': sid, 'description': s['title'], 'status': st}
                    if st == 'completed': d['result'] = 'ok'
                    add('step', d, ts)
        elif ty == 'newPlanStep':
            sid = STEP_IDS.get(e['stepId'], e['stepId'])
            if step_cur.get(sid) != 'running':
                step_cur[sid] = 'running'
                add('step', {'id': sid, 'description': e['title'], 'status': 'running'}, ts)
        elif ty == 'explanation':
            add('thinking', {'step_id': STEP_IDS.get(e.get('planStepId'), e.get('planStepId')), 'text': e.get('content', '')}, ts)
        elif ty == 'toolUsed':
            tool = e.get('tool')
            name, fn = {'browser': ('browser', 'browser_navigate'), 'text_editor': ('file', 'file_write'),
                        'terminal': ('shell', 'shell_exec'), 'media_viewer': ('file', 'file_read')}.get(tool, (tool, tool))
            if tool == 'suggestion':
                continue
            args, content = {}, {}
            det = e.get('detail') or {}
            if tool == 'browser':
                b = det.get('browser', {})
                args = {'url': b.get('url')}
                content = {'url': b.get('url'), 'title': None, 'screenshot_url': None}
            elif tool == 'text_editor':
                t = det.get('textEditor', {})
                args = {'path': t.get('path'), 'content': t.get('content')}
                content = {'content': t.get('content'), 'old_content': t.get('oldContent') or None}
            elif tool == 'terminal':
                t = det.get('terminal', {})
                out = ''.join(t.get('output') or [])
                args = {'command': t.get('command')}
                content = {'console': [{'command': t.get('command'), 'output': out, 'exit_code': 0}]}
            elif tool == 'media_viewer':
                m = det.get('mediaViewer', {})
                args = {'path': m.get('filePath')}
                fname = os.path.basename(m.get('filePath') or '')
                content = {'image': ASSET.get(fname), 'path': m.get('filePath')}
                content['asset'] = ASSET.get(fname)
            render = None
            if e.get('noRender') is False:
                render = 'file_card' if tool == 'text_editor' else ('image' if tool == 'media_viewer' else 'row')
            base = {'tool_call_id': e['actionId'], 'name': name, 'function': fn, 'args': args, 'render': render,
                    'brief': e.get('brief'), 'step_id': STEP_IDS.get(e.get('planStepId'), e.get('planStepId')),
                    'action': (e.get('message') or {}).get('action'), 'param': (e.get('message') or {}).get('param')}
            add('tool', dict(base, status='calling'), ts)
            add('tool', dict(base, status='called', content=content, duration_ms=0), ts + 1500)
        elif ty == 'chat' and e['sender'] == 'assistant':
            d = {'role': 'assistant', 'content': e['content']}
            atts = []
            for a in e.get('attachments') or []:
                item = {'type': a.get('type'), 'filename': a.get('filename'), 'path': a.get('path'),
                        'content_type': a.get('contentType'), 'bytes': a.get('contentLength'),
                        'title': a.get('title'), 'asset': ASSET.get(a.get('filename'))}
                atts.append(item)
            if atts:
                d['attachments'] = atts
            add('message', d, ts)
        elif ty == 'fileOperationPromotion':
            add('artifact', {'path': e.get('filePath'), 'suggestion': e.get('suggestion')}, ts)
            final_status[1] = ts
    end_ts = max(t for t in final_status if t) if any(final_status) else evs[-1]['timestamp']
    if final_status[0]:
        add('status_update', {'agent_status': 'completed'}, end_ts + 300)
    add('done', {}, end_ts + 900)

    out = {
        '$comment': 'Replay data for the public share page. Generated by qa/tools/build-share-fixture.py from '
                    'the site\'s own getSessionView response (qa/share-fixture-raw.json). Event names/shapes follow '
                    'the clone WS v2 protocol; text, tool calls, plan states and attachments are verbatim.',
        'source': {
            'url': 'https://manus.im/share/lR2i9COtWc3esId2bPF0B0',
            'session_id': 'lR2i9COtWc3esId2bPF0B0',
            'title': data['sessionMeta']['sharedSession']['title'],
            'created_at': datetime.datetime.fromtimestamp(1773036887.822, datetime.timezone(datetime.timedelta(hours=9))).isoformat(),
            'run_duration_ms': events[-1]['t_ms'],
            'captured_at': '2026-12-07T06:25:00+09:00',
            'api': [
                'GET https://api.manus.im/api/chat/getSessionView?sessionId=lR2i9COtWc3esId2bPF0B0&type=shared&layout=events',
                'GET https://api.manus.im/api/chat/getSessionFilesV2?sessionId=lR2i9COtWc3esId2bPF0B0&type=shared',
                'GET https://api.manus.im/api/chat/getSessionOutline?sessionId=lR2i9COtWc3esId2bPF0B0&type=shared',
            ],
            'raw_event_count': len(evs),
            'raw_types': sorted({e['type'] for e in evs}),
        },
        'display': {
            'header_title': data['sessionMeta']['sharedSession']['title'],
            'model_badge': 'Max',
            'model_label': 'Manus 2.0 Max',
            'user_message': evs[0]['content'],
            'user_message_plain': 'analyze the social sentiment of https://www.reddit.com/r/ManusOfficial/ over the past 48 hours',
            'date_stamp': '2026-03-09 15:14 KST (page renders "Mar 9 3:14 PM" with an en-US browser in Asia/Seoul)',
            'replay_bar': 'Manus task replay completed.',
            'step_total': 4,
            'final_step_title': 'Deliver final sentiment analysis report to user',
            'task_completed_row': 'Task completed',
            'file_cards': [
                {'filename': 'reddit_data_complete.md', 'kind': 'Markdown', 'bytes': 3847, 'asset': ASSET['reddit_data_complete.md']},
                {'filename': 'sentiment_report.md', 'kind': 'Markdown', 'bytes': 10445, 'asset': ASSET['sentiment_report.md']},
            ],
            'chat_images': [
                {'filename': 'sentiment_dashboard.png', 'box': [34, 444, 202, 200], 'asset': ASSET['sentiment_dashboard.png']},
                {'filename': 'theme_author_analysis.png', 'box': [240, 455, 200, 180], 'asset': ASSET['theme_author_analysis.png']},
            ],
        },
        'plan': [{'id': STEP_IDS[k], 'description': v['title'], 'startedAt': v.get('startedAt'), 'endAt': v.get('endAt')}
                 for k, v in zip(STEP_IDS.keys(), evs[50]['tasks'])],
        'assets': ASSET,
        'replay': {
            'note': 't_ms is the real offset from the first event (total ~7.5 min). A demo replay should compress it: '
                    'either divide t_ms by ~40 (≈11 s total) or use a fixed 600-900 ms per event as frontend/src/stores/ws.js does today.',
            'total_ms': events[-1]['t_ms'],
            'event_count': len(events),
        },
        'events': events,
    }
    json.dump(out, open(OUT, 'w'), ensure_ascii=False, indent=1)
    print('wrote', OUT, 'events', len(events))


if __name__ == '__main__':
    main()
