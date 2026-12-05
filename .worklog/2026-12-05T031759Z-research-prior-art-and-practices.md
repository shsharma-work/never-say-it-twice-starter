**Their words:**
Can you perform the research on how to perform such tasks? like how smart people in the industry doing the same things. what are dos and don;ts 

How this how system looks like? understand each and every aspects. 
Also check if something similar is already there in the market or github. 

What are the recommended way we should use to build the same system?

**What I did:**
I started three helper agents in parallel. One surveyed existing tools (Claude Code plugins such as hookify, claude-mem and claude-reflect, other coding agents' rules and memories, and memory libraries such as Mem0, Zep/Graphiti and Letta). One researched industry and research practice on agent memory and context engineering, including dos, don'ts and evaluation methods. One read the current Claude Code hooks, plugin and memory docs and the organisers' Proxify guides. They reported their findings back to me.
I combined their reports into RESEARCH.md: prior art with a gap analysis, principles, dos and don'ts, the Claude Code mechanics that shape the design, a system diagram and the recommended build approach.
I updated PLAN.md with what changed. Folder scope now relies on native path rules with no re-injection. A similarity gate with supersede (not delete) keeps files clean. Rules get anchors that are re-checked for staleness. Only the user's words and verified outcomes create memory. Files are written by the plugin's own command. Testing uses a two-session harness.

**Files changed:**
- RESEARCH.md (one folder above this repo)
- PLAN.md (one folder above this repo)
- .worklog/2026-12-05T031759Z-research-prior-art-and-practices.md

**Where it stands:**
Done: the research is written up and the plan is updated. Waiting for them to approve before building starts. Nothing committed.
