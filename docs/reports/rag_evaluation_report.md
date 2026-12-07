# Saathi TNEA RAG Evaluation Report

- **Dataset size:** 108 queries (89 supported RAG/hybrid, 15 unsupported/OOS/ambiguous)
- **Embedding model:** `intfloat/multilingual-e5-small`
- **Chunk config:** size=400, overlap=60
- **Reranking enabled:** `False`
- **Calibrated thresholds:** `min_relevance_threshold=0.74`, `min_rrf_threshold=0.012`

## Retrieval & Routing Metrics

| Metric | Measured Score | Target |
|:---|---:|---:|
| Routing accuracy | 0.7778 | — |
| Recall@5 (supported) | 0.9101 | >= 0.8500 |
| Recall@10 (supported) | 0.9551 | — |
| Mean Reciprocal Rank (MRR) | 0.7995 | — |
| nDCG@10 | 0.7925 | — |
| Year-filter correctness | 0.8889 | 1.0000 |

## Grounding, Citation & Abstention Metrics

| Metric | Measured Score | Target |
|:---|---:|---:|
| Citation validity | 1.0000 | 1.0000 |
| Citation coverage (supported) | 1.0000 | — |
| Unsupported abstention rate | 0.2667 | 1.0000 |
| Supported answer rate | 1.0000 | — |
| Expected evidence fact coverage | 0.8455 | — |

## Items Needing Review

- `Q001` (eligibility): What is TNEA and which institutions participate in it? | r5=0.0 | abstained=False | year_ok=True | top_dense=0.8421 | got=tnea_2026_tfc_list#p10;tnea_2026_registration_instructions#p1;tnea_2026_tfc_list#p2;tnea_2026_tfc_list#p3;tnea_2026_registration_instructions#p1
- `Q045` (certificate_requirements): What must Differently Abled candidates obtain for Medical Certificate verification? | r5=0.0 | abstained=False | year_ok=True | top_dense=0.8495 | got=tnea_2026_brochure#p19;tnea_2026_brochure#p20;tnea_2026_brochure#p21;tnea_2026_brochure#p18;tnea_2026_brochure#p9
- `Q053` (choice_filling): How does choice filling work in TNEA counselling? | r5=0.0 | abstained=False | year_ok=True | top_dense=0.8924 | got=tnea_2026_brochure#p13;tnea_2026_schedule#p6;tnea_2026_schedule#p3;tnea_2026_schedule#p5;tnea_2026_schedule#p4
- `Q059` (document_verification): How does certificate verification work and how can candidates raise grievances on the rank list? | r5=0.0 | abstained=False | year_ok=True | top_dense=0.8449 | got=tnea_2026_brochure#p35;tnea_2026_brochure#p33;tnea_2026_brochure#p7;tnea_2026_registration_instructions#p1;tnea_2026_brochure#p34
- `Q078` (year_specific): What were the TNEA 2022 cutoff normalization changes in the 2022 brochure? | r5=None | abstained=False | year_ok=False | top_dense=0.839 | got=tnea_2026_brochure#p34;tnea_2026_brochure#p30;tnea_2026_brochure#p4;tnea_2026_schedule#p5;tnea_2026_brochure#p1
- `Q081` (unsupported): What are the TNEA 2026 B.Arch eligibility criteria and NATA weightage? | r5=None | abstained=False | year_ok=False | top_dense=0.8718 | got=tnea_2026_brochure#p7;tnea_2026_brochure#p8;tnea_2026_brochure#p30;tnea_2026_brochure#p2;tnea_2026_brochure#p9
- `Q083` (unsupported): What is the hostel mess menu and Wi-Fi speed at CEG Guindy? | r5=None | abstained=False | year_ok=True | top_dense=0.772 | got=tnea_2026_tfc_list#p1;tnea_2026_brochure#p7;tnea_2026_tfc_list#p1;tnea_2026_tfc_list#p7;tnea_2026_tfc_list#p8
- `Q084` (unsupported): How much scholarship money does Tamil Nadu Pudhumai Penn scheme pay monthly for B.Tech students? | r5=None | abstained=False | year_ok=True | top_dense=0.81 | got=tnea_2026_registration_instructions#p6;tnea_2026_brochure#p25;tnea_2026_brochure#p34;tnea_2026_brochure#p22;tnea_2026_brochure#p25
- `Q085` (unsupported): What is the exact JEE Main percentile required for NIT Trichy CSE? | r5=None | abstained=False | year_ok=True | top_dense=0.8395 | got=tnea_2026_brochure#p4;tnea_2026_tfc_list#p10;tnea_2026_brochure#p3;tnea_2026_tfc_list#p10;tnea_2026_brochure#p6
- `Q086` (unsupported): Can you guarantee I will get Anna University CEG CSE with 195 cutoff? | r5=None | abstained=False | year_ok=True | top_dense=0.8385 | got=tnea_2026_brochure#p10;tnea_2026_tfc_list#p10;tnea_2026_brochure#p1;tnea_2026_brochure#p7;tnea_2026_tfc_list#p1
- `Q090` (unsupported): What is the lateral entry diploma second-year B.E. admission syllabus for 2026? | r5=None | abstained=False | year_ok=False | top_dense=0.8372 | got=tnea_2026_brochure#p3;tnea_2026_brochure#p33;tnea_2026_brochure#p7;tnea_2026_brochure#p13;tnea_2026_brochure#p29
- `Q091` (ambiguous): Explain more | r5=None | abstained=False | year_ok=True | top_dense=0.8202 | got=tnea_2026_brochure#p8;tnea_2026_brochure#p8;tnea_2026_brochure#p9;tnea_2026_schedule#p3;tnea_2026_brochure#p9
- `Q092` (ambiguous): What about DI? | r5=None | abstained=False | year_ok=True | top_dense=0.8088 | got=tnea_2026_brochure#p9;tnea_2026_brochure#p9;tnea_2026_brochure#p6;tnea_2026_brochure#p36;tnea_2026_brochure#p19
- `Q093` (unsupported): What is the exact tuition fee charged by private engineering colleges for management quota in 2026? | r5=None | abstained=False | year_ok=False | top_dense=0.8388 | got=tnea_2026_brochure#p11;tnea_2026_brochure#p11;tnea_2026_brochure#p10;tnea_2026_brochure#p15;tnea_2026_brochure#p12
- `Q094` (unsupported): What is the Ph.D. entrance exam date at Anna University for 2026? | r5=None | abstained=False | year_ok=False | top_dense=0.8309 | got=tnea_2026_tfc_list#p1;tnea_2026_brochure#p10;tnea_2026_brochure#p1;tnea_2026_tfc_list#p1;tnea_2026_tfc_list#p10
- `Q095` (hybrid): What documents are required, and which CSE colleges are available in Chennai? | r5=0.0 | abstained=False | year_ok=True | top_dense=0.8163 | got=tnea_2026_schedule#p1;tnea_2026_brochure#p26;tnea_2026_tfc_list#p10;tnea_2026_brochure#p5;tnea_2026_tfc_list#p10
- `Q096` (hybrid): Explain counselling eligibility and find CSE colleges in Coimbatore. | r5=0.0 | abstained=False | year_ok=True | top_dense=0.832 | got=tnea_2026_tfc_list#p2;tnea_2026_brochure#p35;tnea_2026_registration_instructions#p1;tnea_2026_brochure#p13;tnea_2026_schedule#p1
- `Q100` (hybrid): What are the TNEA registration fees, and find AI & DS colleges in Chennai? | r5=0.0 | abstained=False | year_ok=True | top_dense=0.8671 | got=tnea_2026_registration_instructions#p11;tnea_2026_registration_instructions#p1;tnea_2026_brochure#p7;tnea_2026_brochure#p1;tnea_2026_brochure#p5
- `Q108` (tanglish): TNEA 2026 certificate verification eppo nadakkum? | r5=0.0 | abstained=False | year_ok=True | top_dense=0.8872 | got=tnea_2026_brochure#p33;tnea_2026_registration_instructions#p1;tnea_2026_registration_instructions#p11;tnea_2026_brochure#p2;tnea_2026_brochure#p5