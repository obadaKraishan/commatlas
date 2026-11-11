# Evidence files

Small aggregate tables behind decisions about `data/journals.csv`. They hold OpenAlex source
metadata and counts (CC0), never works records.

| File | What it is |
|---|---|
| `topic_share_candidates_2026-11-11.csv` | The 147 journals proposed in S1 by the topic-share rule: at least 200 works since 2000 and more than 50% of topic-classified works in OpenAlex's Communication subfield (3315). Columns: source id, name, Communication works, works with a topic, all works, share, ISSNs, publisher, country, DOAJ, tier |
| `topic_share_pool_2026-11-11.csv` | Every source checked in S1 (709 sources with at least 101 Communication works since 2000), with its share; `listed` marks sources already in the list then |

The topic-share rule was dropped in S2 (decision D2 in the maintainer's answers to report R10)
in favour of the SCImago (SJR) Communication category; see `docs/journal-list.md`. The
proposals that are not in that category stay in `journals.csv` as `include=no` with the reason
"replaced by the SJR rule", and these files keep their evidence.

Both files were written by `commatlas journals propose --evidence ... --pool ...` on
2026-11-11 (works from 2000-01-01 to 2026-11-11).
