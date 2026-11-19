# Supplementary material

Material the paper refers to as supplementary.

## prompts/

The prompts as they were sent, one file per prompt; the first line of each file
says what it is.

| Files | Content |
|---|---|
| `datasets_*.txt` | prompts of the dataset pipeline: extraction of dataset names from census papers (`p2d`), URL step, search, release location, triage, and the loading specifications |
| `instruments_judge_variants.txt` | the five variants of the judge prompt; each changes one thing against a judge prompt printed in the paper |
| `instruments_chat_*.txt` | chat templates as applied to the judge prompts for the open-weight judges |
| `instruments_guard_*.txt` | prompt formats of the guard models (Llama Guard 1 to 4, ShieldGemma, WildGuard), taken from the models' own templates and model cards |

## tables/

LaTeX sources of the full tables that are shortened or summarised in the
paper: the list of datasets with sources and licences (`datasets_all.tex`), the
loading and LLM steps of the dataset pipeline, the judge prompt variants and the
cross-judge comparison, Perspective scores by language, and the validity tables
(datasets with human labels, criterion validity, known groups, scoreboards).
They are `longtable` and `table*` environments and use the citation keys of the paper.
