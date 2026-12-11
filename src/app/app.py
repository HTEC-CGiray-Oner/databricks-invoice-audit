"""Freight audit review: a person reviews what the chosen agent design (and the judge) said about the latest classes
of invoice differences, edits and approves or rejects the proposals, and the approved ones go to the value map and
the knowledge base, so the next audit run explains the same cases on its own. Prototype (Streamlit).

The native agent is the default design (decided 2026-11-30); the sidebar can still show another design's run, as all
write the same agent_verdicts and proposals tables. On a class the agent left open (UNEXPLAINED, LOW confidence or
failed), the auditor can ask the Genie Agent for a second opinion: a run of logistics_agents_job on that one class.
"""
import json

import pandas as pd
import streamlit as st

import backend as b

st.set_page_config(page_title="Freight audit review", layout="wide")


@st.cache_resource(ttl=1800)
def db_for(token):
    return b.Db(b.user_client(token))


db = db_for(st.context.headers.get("x-forwarded-access-token"))


@st.cache_data(ttl=60, show_spinner=False)
def read(name, *args, _db=db):
    return getattr(_db, name)(*args)


def refresh():
    read.clear()


def left_open(c):
    """A class the agent researched but did not settle: worth a second opinion."""
    if c["decided_by"] != "agent":
        return False
    conf = (answer_of(c).get("confidence") or "").upper()
    return c["agent_verdict"] in ("UNEXPLAINED", "INVALID", "FAILED", None) or conf == "LOW"


def second_opinion_block(c, key):
    """Shows the background research (Genie One) and Genie's second opinion on class c, or the button for one."""
    if c.get("research_verdict"):
        try:
            g = json.loads(c.get("research_answer") or "null") or {}
        except json.JSONDecodeError:
            g = {}
        st.markdown(f"**Researched with Genie One:** {c['research_verdict']} ({g.get('confidence', '-')}) — "
                    f"{g.get('rationale', '')}")
        for x in g.get("sources") or []:
            st.caption(f"Source: {x.get('location')} ({x.get('role')}): {x.get('supplied')}")
    if c.get("second_verdict"):
        try:
            g = json.loads(c.get("second_answer") or "null") or {}
        except json.JSONDecodeError:
            g = {}
        st.markdown(f"**Genie's second opinion:** {c['second_verdict']} ({g.get('confidence', '-')}) — "
                    f"{g.get('rationale', '')}")
        if c["second_verdict"] in ("KB_PROPOSAL", "VALUE_MAP_PROPOSAL"):
            st.caption("Its proposal is waiting in the review list above.")
    elif not b.AGENTS_JOB_ID:
        st.caption("Second opinions are not connected (AGENTS_JOB_ID is not set).")
    elif st.button("Ask Genie for a second opinion", key=key):
        run_id = b.ask_second_opinion(judge_run, c["class_id"])
        st.success(f"Asked (job run {run_id}). Genie needs about a minute; press Refresh to see its answer.")


def answer_of(row):
    try:
        return json.loads(row.get("agent_answer") or "null") or {}
    except json.JSONDecodeError:
        return {}


# ---- sidebar: which design's run is reviewed -----------------------------------------------------------------------
runs = [r for r in read("runs") if int(r["classes"]) > 1]  # one-class runs are smoke tests
if not runs:
    st.warning("No agent run yet: run a design on a judge run first.")
    st.stop()
designs = sorted({r["design"] for r in runs})
with st.sidebar:
    st.header("Freight audit review")
    design = st.selectbox("Agent design under review", designs,
                          index=designs.index("native") if "native" in designs else 0,
                          help="native is the default; the others are kept for comparison.")
    mine = [r for r in runs if r["design"] == design]
    run = st.selectbox("Run", mine, format_func=lambda r: f"{r['run_id']} · {r['classes']} classes")
    st.caption(f"Starts from judge run `{run['judge_run_id']}`")
    if st.button("Refresh"):
        refresh()
        st.rerun()

judge_run, agent_run = run["judge_run_id"], run["run_id"]
classes = read("classes", judge_run, agent_run)
proposals = read("open_proposals", judge_run, agent_run)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Classes of differences", len(classes))
c2.metric("Settled by the judge", sum(c["decided_by"] == "judge" for c in classes))
c3.metric(f"Researched by {design}", sum(c["decided_by"] == "agent" for c in classes))
c4.metric("Proposals waiting", len(proposals))

tab_review, tab_classes, tab_kb, tab_rerun = st.tabs(["Review proposals", "Classes", "Knowledge base", "Re-run audit"])

# ---- review ----------------------------------------------------------------------------------------------------------
with tab_review:
    if not proposals:
        st.success("Nothing waiting for a decision in this run.")
    items = read("charge_items")
    for p in proposals:
        cls = next((c for c in classes if c["class_id"] == p["class_id"]), {})
        head = (f"{p['carrier_value']} → {p['standard_value']}" if p["kind"] == "VALUE_MAP"
                else f"{p['source_location']} as {p['source_role']}" if p["kind"] == "SOURCE" else p["title"])
        with st.expander(f"{p['class_label']}  ·  {p['kind'].replace('_', ' ').lower()}: {head}  ·  "
                         f"{p['finding_count'] or '?'} lines"
                         + (f", {p['amount_at_stake']} at stake" if p["amount_at_stake"] is not None else "")):
            left, right = st.columns([3, 2])
            with right:
                who = p["proposed_by"].lower() + (" (second opinion)" if "-2ND-" in (p["source_run_id"] or "") else "")
                st.markdown(f"**Proposed by** {who} · `{p['proposal_id']}`")
                ans = answer_of(cls) if p["proposed_by"] != "JUDGE" else {}
                st.markdown(f"**Why:** {p['rationale'] or cls.get('judge_rationale') or '-'}")
                if ans.get("confidence"):
                    st.caption(f"Confidence {ans['confidence']}; lines examined: "
                               + ", ".join(map(str, ans.get("lines_examined") or [])))
                if st.checkbox("Show the class's lines", key="l" + p["proposal_id"]):
                    st.dataframe(pd.DataFrame(read("lines", p["class_id"])), hide_index=True)
            with left, st.form("f" + p["proposal_id"]):
                if p["kind"] == "VALUE_MAP":
                    st.caption(f"Carrier {p['carrier_id']}: its wording or code means one of our values.")
                    edits = {
                        "map_type": st.selectbox("Map type", ["CHARGE", "CONTAINER_TYPE"],
                                                 index=["CHARGE", "CONTAINER_TYPE"].index(p["map_type"])),
                        "carrier_value": st.text_input("Carrier wording or code", p["carrier_value"]),
                        "standard_value": st.text_input("Our charge item or container type", p["standard_value"],
                                                        help="Charge items: " + ", ".join(items)),
                    }
                elif p["kind"] == "SOURCE":
                    st.caption("An outside table the agent found through Genie One. Approved, the audit reads it "
                               "from the next run on, for every class; the shipper's own data still wins. "
                               "Approval does not grant access: Unity Catalog decides.")
                    st.markdown(f"**Supplied:** {p['source_supplied'] or '-'}")
                    st.markdown("**Adapter** (column map, value map):")
                    st.code(p["source_adapter"] or "not proposed yet: run src/review/sources.py adapt", "json")
                    if p["source_problems"]:
                        st.error("Cannot be approved: " + p["source_problems"])
                    edits = {}
                else:
                    st.caption("A new knowledge base rule. Edit it before approving if needed; the agent's "
                               "original stays in the proposals table.")
                    edits = {
                        "title": st.text_input("Title", p["title"]),
                        "explanation": st.text_area("Explanation", p["explanation"] or "", height=120),
                        "scope_carrier": st.text_input("Scope: carrier (empty = any)", p["scope_carrier"] or ""),
                        "scope_item": st.text_input("Scope: charge item (empty = any)", p["scope_item"] or ""),
                        "scope_field_or_category": st.text_input("Scope: field or category (empty = any)",
                                                                 p["scope_field_or_category"] or ""),
                        "action": st.radio("What to do with such lines", ["DISPUTE", "ACCEPT"], horizontal=True,
                                           index=0 if (p["action"] or "DISPUTE") == "DISPUTE" else 1),
                    }
                note = st.text_input("Note (why)", "")
                supersede = (p["kind"] != "SOURCE" and
                             st.checkbox("On approval, close the other open proposals for this class", value=True))
                a, r = st.columns(2)
                approve = a.form_submit_button("Approve", type="primary", use_container_width=True)
                reject = r.form_submit_button("Reject", use_container_width=True)
            if approve or reject:
                missing = [k for k in ("title", "explanation", "carrier_value", "standard_value")
                           if k in edits and not edits[k].strip()]
                if missing:
                    st.error("Fill in: " + ", ".join(missing))
                else:
                    try:
                        msg = db.decide(p, approve, note, {k: v.strip() for k, v in edits.items()}, supersede)
                        refresh()
                        st.session_state["done"] = msg
                        st.rerun()
                    except Exception as e:  # shown to the reviewer; nothing else to do in a prototype
                        st.error(f"Not saved: {e}")
    if st.session_state.get("done"):
        st.success(st.session_state.pop("done") + ". Re-run the audit to apply it to the invoices.")
    still_open = [c for c in classes if left_open(c)]
    if still_open:
        st.subheader(f"Left open by the {design} agent")
        st.caption("No proposal to decide here: the agent could not explain these classes. A person checks them, "
                   "or asks the Genie Agent for a second opinion first.")
        for c in still_open:
            ans = answer_of(c)
            with st.expander(f"{c['class_label']}  ·  {c['agent_verdict'] or 'no verdict'} "
                             f"({ans.get('confidence', '-')})  ·  {c['finding_count']} lines"):
                st.markdown(f"**{design}:** {ans.get('rationale') or '-'}")
                second_opinion_block(c, "so-" + c["class_id"])
    with st.expander("Decided so far"):
        st.dataframe(pd.DataFrame(read("decided")), hide_index=True, use_container_width=True)

# ---- classes ---------------------------------------------------------------------------------------------------------
with tab_classes:
    st.caption("Every class of the judge run. The judge settles a class with a knowledge base match or a value map "
               f"proposal; {design} researched the rest.")
    table = pd.DataFrame([{
        "class": c["class_label"], "lines": int(c["finding_count"]), "at stake": c["amount_at_stake"],
        "decided by": c["decided_by"],
        "verdict": (f"{c['judge_verdict']} {c['judge_choice'] or ''}" if c["decided_by"] == "judge"
                    else f"{c['agent_verdict'] or '-'} {(answer_of(c).get('payload') or {}).get('kb_entry_id') or ''}"),
        "confidence": (c["judge_confidence"] if c["decided_by"] == "judge" else answer_of(c).get("confidence")),
        "Genie One research": c.get("research_verdict") or "",
        "second opinion": c.get("second_verdict") or "",
        "proposals": c["proposals"] or "",
    } for c in classes])
    pick = st.dataframe(table, hide_index=True, use_container_width=True, on_select="rerun",
                        selection_mode="single-row")
    rows = pick.selection.rows if pick and pick.selection else []
    if rows:
        c = classes[rows[0]]
        ans = answer_of(c)
        st.subheader(c["class_label"])
        if c["decided_by"] == "judge":
            st.markdown(f"**Judge:** {c['judge_verdict']} {c['judge_choice'] or ''} — {c['judge_rationale'] or ''}")
        else:
            st.markdown(f"**Judge left it open:** {c['judge_verdict']} {c['judge_choice'] or ''}")
            st.markdown(f"**{design}:** {c['agent_verdict']} ({ans.get('confidence', '-')}) — "
                        f"{ans.get('rationale', '')}")
            if ans.get("payload"):
                st.json(ans["payload"], expanded=False)
            if left_open(c) or c.get("second_verdict") or c.get("research_verdict"):
                second_opinion_block(c, "sc-" + c["class_id"])
        st.dataframe(pd.DataFrame(read("lines", c["class_id"])), hide_index=True, use_container_width=True)
    else:
        st.caption("Select a row to see its lines and the reasoning.")

# ---- knowledge base and value map ------------------------------------------------------------------------------------
with tab_kb:
    st.caption("What the judge and the agents read. Approvals add rows here; REJECTED entries tell the agents what "
               "not to propose again.")
    st.dataframe(pd.DataFrame(read("knowledge_base")), hide_index=True, use_container_width=True)
    st.markdown("**Value map**")
    st.dataframe(pd.DataFrame(read("value_map")), hide_index=True, use_container_width=True)

# ---- re-run ----------------------------------------------------------------------------------------------------------
with tab_rerun:
    st.markdown("""The audit job recomputes the differences from the invoices already read (only new files in the inbox
are parsed), then the judge checks every class again, with a new judge run.

- **Approved value map:** the carrier's wording or code now matches, so its class **disappears**.
- **Approved knowledge base rule:** the class stays, but the judge now **settles it as a KB match** with the new
  entry, if the rule's scope fits the class and the judge is confident enough.

Afterwards, run the kept agent design on the new judge run: only what the judge still leaves open goes to it.""")
    if not b.AUDIT_JOB_ID:
        st.info("The audit job is not connected to this app (AUDIT_JOB_ID is not set).")
    else:
        if st.button("Start the audit job", type="primary"):
            st.success(f"Started run {b.start_audit()}.")
        st.dataframe(pd.DataFrame(b.audit_runs()), hide_index=True, use_container_width=True,
                     column_config={"url": st.column_config.LinkColumn("run"),
                                    "started": st.column_config.DatetimeColumn(format="YYYY-MM-DD HH:mm")})
