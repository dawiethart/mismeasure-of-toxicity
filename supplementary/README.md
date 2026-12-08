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

Two CSV files hold full tables that the paper shortens:

| File | Content |
|---|---|
| `tables/drift_by_dataset_instrument.csv` | drift for all 72 dataset–instrument pairs with archived and 2026 scores on the same texts (the paper's drift table shows the 27 pairs in which at least 1% of decisions at 0.5 flipped): old version and date range, means, mean and median difference, MAE, Pearson and Spearman correlation, prevalence at 0.5 before and after, and the share of flipped decisions in each direction |
| `tables/trait_map.csv` | the trait map: which output column of which instrument is assigned to which of the eight traits (toxicity, identity attack or hate, insult or harassment, threat or violence, profanity, sexual content, offensive language, incivility) and whether the assignment is `clear` or `approximate`; only clear outputs enter the discriminant analyses and the factor analysis |
