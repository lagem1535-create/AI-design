# -*- coding: utf-8 -*-
"""aitell_server.py - 앱이 호출하는 서버. 노트북에서 create_app() 으로 만든다.

  GET  /health          상태 확인
  POST /jobs            {brief, page}  -> {id}
  GET  /jobs/{id}       진행 상황과 결과
  POST /lint            {html}         -> 규칙 위반 목록
"""
import json, queue, threading, time, traceback, uuid
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import aitell as A


class JobIn(BaseModel):
    brief: str
    page: bool = True


class LintIn(BaseModel):
    html: str


def create_app(plan_fn, key=None, provider="gemini", frontier_model="gemini-3.5-flash-lite",
               model_name="", check_responsive=False, max_fix_rounds=2):
    """plan_fn(brief) -> (plan, errors). 모델이 없으면 예시 계획을 돌려주는 함수를 넣어도 된다."""
    app = FastAPI(title="ai-design")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    jobs, q = {}, queue.Queue()

    def upd(j, **kw):
        j.update(kw)

    def run(j):
        brief = j["brief"]
        try:
            upd(j, status="running", stage="plan")
            plan, errs = plan_fn(brief)
            if not isinstance(plan, dict) or "sections" not in plan:
                raise RuntimeError("계획을 만들지 못했다: " + "; ".join(errs[:3]))
            upd(j, plan=plan, errors=errs)
            upd(j, stage="design")
            svg = {}
            roots = {}
            for name, mobile in (("desktop", False), ("mobile", True)):
                root = A.build_design(plan, mobile=mobile)
                svg[name] = A.to_svg(root)
                roots[name] = root
            d = plan["direction"]
            notes = (f"{plan.get('notes', '')}\n\n- 분위기: {d.get('mood', '')}\n- 폰트: {json.dumps(d['fonts'], ensure_ascii=False)}"
                     f"\n- 모양: {d['shape_language']} / 구역 구분: {d['separator']}"
                     f"\n- 구역: {', '.join(s['pattern'] for s in plan['sections'])}")
            prompt = A.frontier_prompt(brief, plan, json.dumps(A.to_penpot_json(roots["desktop"]), ensure_ascii=False))
            upd(j, svg=svg, notes=notes, prompt=prompt)
            if j["page"] and key:
                upd(j, stage="page")
                msgs = [dict(role="user", content=prompt)]
                html, rounds = None, []
                for rnd in range(max_fix_rounds + 1):
                    raw = A.call_frontier(msgs, provider, frontier_model, key)
                    html = A.extract_html(raw)
                    viol = A.lint_html(html)
                    note = None
                    if check_responsive:
                        rv, _, note = A.check_responsive(html)
                        viol += rv
                    rounds.append(dict(round=rnd, violations=viol, note=note))
                    upd(j, html=html, rounds=rounds)
                    if not viol:
                        break
                    msgs += [dict(role="assistant", content=raw), dict(role="user", content=A.fix_prompt(viol))]
            elif j["page"]:
                upd(j, rounds=[dict(round=0, violations=[], note="API 키가 없어 HTML 은 만들지 않았다")])
            upd(j, status="done", stage="done")
        except Exception as ex:
            traceback.print_exc()
            upd(j, status="error", stage="error", error=str(ex))
        j["finished"] = time.time()

    def worker():
        while True:
            jid = q.get()
            run(jobs[jid])

    threading.Thread(target=worker, daemon=True).start()

    @app.get("/health")
    def health():
        return dict(ok=True, model=model_name, frontier=bool(key), frontier_model=frontier_model, provider=provider,
                    queue=q.qsize())

    @app.post("/jobs")
    def new_job(inp: JobIn):
        brief = inp.brief.strip()
        if not brief or len(brief) > 500:
            raise HTTPException(400, "요청은 1~500자")
        jid = uuid.uuid4().hex[:10]
        jobs[jid] = dict(id=jid, brief=brief, page=inp.page, status="queued", stage="queued", created=time.time())
        for old in [k for k, v in jobs.items() if v.get("finished") and time.time() - v["finished"] > 3600]:
            jobs.pop(old, None)
        q.put(jid)
        return dict(id=jid)

    @app.get("/jobs/{jid}")
    def get_job(jid: str):
        if jid not in jobs:
            raise HTTPException(404, "없는 작업")
        return jobs[jid]

    @app.post("/lint")
    def lint(inp: LintIn):
        return dict(violations=A.lint_html(inp.html))

    return app
