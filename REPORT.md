# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Trần Anh Duy · **MSSV:** 2A202603494 · **Provider / model:** OpenRouter (`LLM_PROVIDER=openai`), `MODEL_STRONG=MODEL_FAST=openai/gpt-6-luna`

## 0. Đọc repo (mục 0.1)

1. Sáu hệ thống trả lời cùng 25 câu bằng cùng model strong. Các hệ thống có retrieval dùng chung bộ sinh câu trả lời, còn `closed_book` dùng prompt riêng vì không có context. `llm.imap()` gom bộ đếm token theo tier của các worker về `Usage` của thread gọi. Cột chi phí mỗi câu chỉ tính khâu trả lời.
2. Metadata có `url`, `title`, `section`, `prev`, `next`, `links` và `symbols`. Loader thêm `slug` và `markdown`. Agent dùng `links` và `next` để tìm trang liên quan. Graph dùng chúng cho `LINKS_TO` và `NEXT`, cùng `symbols` cho `MENTIONS` và `MEMBER_OF`. `prev` được lưu để giữ thông tin điều hướng.
3. Bộ câu hỏi gồm 13 `single_hop`, 4 `multi_hop`, 3 `cross_component`, 2 `aggregation`, 2 `unanswerable` và 1 `conflict`. Giả thuyết là flat gặp khó nhất ở câu nhiều bước, liên thành phần hoặc có nguồn mâu thuẫn vì phải tìm đủ các phần bằng chứng trong một lượt truy xuất.

## 1. Khám phá corpus

| Section | Số trang |
|---|---|
| `about` | 5 |
| `basics` | 8 |
| `best-practices` | 7 |
| `examples` | 13 |
| `features` | 12 |
| `graph-nexus` | 3 |
| `installing` | 10 |
| `integrations` | 6 |
| `site` | 1 |
| `timeline-js` | 24 |
| `timeline-react` | 21 |

- Trang dài nhất là `graph-nexus-timeline-js-api` (41.246 ký tự). Trang ngắn nhất là `examples-teammessages` (105 ký tự). Độ dài tính trên phần Markdown sau metadata.
- Có 16 cặp trang gần trùng khi chỉ so giữa các section, dùng Jaccard trên shingle 5 từ với ngưỡng 0,5.
- Ba API symbol xuất hiện trên nhiều trang nhất là `Chart.load` (12), `Chart.layout` (10) và `Chart.foreground` (8). Mỗi symbol được đếm tối đa một lần trên mỗi trang.

Các trang gần trùng, nhất là giữa Timeline JS và React, có thể chiếm nhiều vị trí trong top-k bằng những đoạn nói cùng một ý. Các câu ghép hoặc câu hỏi về điều kiện tương thích cần thông tin ở nhiều trang. Với PDF export, lấy được một nguồn liên quan vẫn chưa đủ để nhận ra tài liệu tự mâu thuẫn.

## 2. Chunking, BM25, flat RAG

| Câu hỏi | Gold page | `fixed` top-6 có gold? | `heading` top-6 có gold? |
|---|---|---|---|
| q01 | `graph-nexus-integrations-webgl` | 1/1 | 1/1 |
| q03 | `graph-nexus-basics-layout-basics` | 1/1 | 1/1 |
| q04 | `graph-nexus-basics-combos`, `graph-nexus-basics-layout-basics` | 2/2 | 2/2 |
| q09 | `graph-nexus-basics-map-mode`, `graph-nexus-basics-combos` | 1/2 | 1/2 |
| q10 | `graph-nexus-features-3d-view`, `graph-nexus-basics-map-mode` | 1/2 | 1/2 |
| q11 | `graph-nexus-features-pdf-export`, `graph-nexus-about-security`, `graph-nexus-integrations-third-party-libraries` | 2/3 | 3/3 |

Đo offline bằng BM25 trên 23 câu có gold page. Cả hai cách tìm được ít nhất một trang gold cho 23/23 câu. `fixed` tìm đủ trang gold ở 19/23 câu, còn `heading` tìm đủ ở 20/23 câu. Recall trung bình theo câu lần lượt là 92,0% và 93,5%.

Breadcrumb mang tiêu đề trang và đề mục vào các đoạn chỉ chứa chi tiết, giúp BM25 nối chúng với từ khóa trong câu hỏi. Tokenizer giữ tên API đầy đủ và thêm các từ tách từ `camelCase`, nên truy vấn như “WebGL support” cũng khớp được `GraphNexus.webGLSupport`.

## 3. Agentic loop

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---|---|---|
| q01 | 1 | `answer` | Judge thấy đủ bằng chứng về `GraphNexus.webGLSupport()`. |
| Câu kiểm tra ngoài benchmark: lần từ PDF Export đến trang về CORS và giải thích cảnh báo ảnh. | 2 | `follow_links(graph-nexus-features-pdf-export) → answer` | Tool xác nhận link đến Cross-Origin Images. Agent nêu ảnh bị bỏ khỏi PDF và sinh cảnh báo `image`. |
| q24 | 2 | `search → search` | Lần đầu thêm 1 mẩu. Lần sau không thêm gì. Câu trả lời từ chối vì tài liệu không nêu giá giấy phép. |

Trung bình agentic dùng 2,16 lời gọi mỗi câu, nhiều hơn flat 1,16. Chênh lệch khoảng 783 token vào và 130 token ra mỗi câu. Độ trễ trung bình tăng từ 2,80 lên 6,01 giây.

## 4. Compiled wiki

- `CONFLICT: PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit [graph-nexus-about-security] vs PDF export requires no additional dependency [graph-nexus-features-pdf-export].`
- Mục *Dependencies* của PDF Export nói trình ghi PDF đã tích hợp. Trang Security yêu cầu import PDFKit và xem SVG-to-PDFKit là tùy chọn. Trang Third-Party Libraries cũng nói PDF export dùng PDFKit. Wiki ghi 23 dòng cảnh báo trên 22 chủ đề. Số cảnh báo gồm cả các trường hợp cần kiểm chứng thêm.
- Lập chỉ mục wiki: 132 lời gọi, 255.290 token vào, 75.576 token ra, chi phí ước tính 0,0633 USD.

## 5. Knowledge graph

Lần dựng offline có 398 node và 1.398 cạnh. Bản đầy đủ có 1.072 node và 3.437 cạnh, với 125 lời gọi (gồm 15 lần thử lại), 163.506 token vào và 180.793 token ra, ước tính 0,1067 USD.

| Nhóm / lớp | Chi tiết theo loại | Tổng |
|---|---|---|
| Node deterministic | Page 110, Section 11, Symbol 266, Object 11 | 398 node |
| Node thêm từ triple | Feature 200, Value 142, Option 115, Component 81, Method 63, Library 28, Mode 23, Event 22 | 674 node |
| Deterministic | MENTIONS 434, LINKS_TO 347, MEMBER_OF 256, IN_SECTION 110, NEXT 95 | 1.242 cạnh |
| LLM | CONFIGURED_BY 262, REQUIRES 134, DEFAULT_IS 119, PART_OF 80, IGNORES 32, ALTERNATIVE_TO 27, INCOMPATIBLE_WITH 19, REPLACED_BY 10 | 683 cạnh |
| Derived | MENTIONED_IN 1.036, RELATED 476 | 1.512 cạnh |

- Trong 689 triple parse được, 0 sai ontology và 6 sai evidence (0,87%). Có 15 câu trả lời trích xuất chạm giới hạn ở lần đầu, tất cả parse được sau lần thử lại.
- Ba triple hữu ích: `Map mode -[IGNORES]-> view3d` (3D View), `PDF chart export -[REQUIRES]-> PDFKit` (Security) và `Tile provider -[DEFAULT_IS]-> OpenStreetMap` (Map Mode).
- Triple sai lọt qua bộ lọc: `Map mode -[INCOMPATIBLE_WITH]-> chart.map().open` (`graph-nexus-basics-map-mode`). Câu trích xác nhận rằng không thể mở combo trong map mode, nhưng không nêu API `chart.map().open`. Bộ lọc kiểm quan hệ, kiểu thực thể và câu trích, nên không kiểm được tên phương thức có được câu trích chứng minh hay không.

## 6. GraphRAG

- q11: subgraph có 47 trang, trong đó có PDF Export, Security và Third-Party Libraries. Cả ba cũng có trong top 6 của flat. Graph còn tới được Upgrading, Rollup và Webpack. Ba trang còn lại trong top 6 của flat là Architecture, Graph Nexus và Chart Export.
- Bỏ hub cut-off làm đồ thị con tăng từ 186 lên 311 node, từ 351 lên 702 cạnh và từ 47 lên 90 trang. Cả hai cấu hình trả cùng câu về PDFKit, bỏ sót phía nói trình ghi tích hợp và cùng được 0,5 điểm.

## 7. Benchmark

Kết quả từ `out/benchmark.md` gồm 6 hệ thống × 25 câu.

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 26% | 0% | 10.94 | 1.6 | 82 / 869 | 0.0004 | 0 |
| flat | 88% | 93% | 2.80 | 1.0 | 999 / 90 | 0.0001 | 0 |
| agentic | 88% | 92% | 6.01 | 2.2 | 1781 / 220 | 0.0003 | 0 |
| wiki | 72% | 96% | 2.43 | 1.0 | 1912 / 102 | 0.0002 | 0 |
| graph | 74% | 93% | 2.58 | 1.0 | 2501 / 100 | 0.0003 | 0 |
| hybrid | 80% | 98% | 2.58 | 1.0 | 2553 / 100 | 0.0003 | 0 |

1. Flat dẫn `single_hop` (96%). Judge cho agentic 83% ở `cross_component` và flat 67%. Ở q14, hai câu trả lời đều nói các thay đổi JavaScript áp dụng y hệt cho React, nhưng judge cho agentic 1 điểm và flat 0,5. Nếu cùng chấm 0,5, hai hệ thống cùng đạt 67% ở nhóm này. Wiki đạt 100% cho nhóm `conflict` chỉ có q11 vì nêu được hai nguồn bất đồng. Flat, agentic và hybrid cùng đạt 88% ở `multi_hop`. Năm hệ thống có retrieval cùng đạt 75% ở `aggregation` và 100% ở `unanswerable`.
2. Recall là theo trang. Ở q11, flat có recall 100% và chỉ được 0,5 điểm vì chọn phía PDFKit. Hybrid có recall tổng thể cao nhất (98%) và accuracy 80%. Có đủ slug trong context vẫn có thể thiếu đoạn mang điều kiện quan trọng hoặc bỏ qua một vế khi tổng hợp.
3. Tính hòa vốn bằng chi phí index chia cho phần chi phí mỗi câu tiết kiệm so với flat. Chi phí trung bình trước khi làm tròn bảng là 0,0001456 USD/câu cho flat, 0,0002416 cho wiki và 0,0003004 cho graph. Phần tiết kiệm âm ở cả hai trường hợp, nên không có điểm hòa vốn so với flat theo cấu hình này.
4. Đối chiếu câu trả lời với đáp án tham chiếu cho kết quả trùng điểm judge ở 5/5 cặp: q01/flat (1, đúng tên API), q10/agentic (1, nêu map mode luôn ở 2D và bỏ qua `view3d`), q11/wiki (1, nêu hai nguồn bất đồng), q18/graph (0,5, đúng điều kiện bản phát hành chính, sai về thời hạn báo trước) và q24/hybrid (1, từ chối vì tài liệu không nêu giá). Judge dùng cùng model với bộ sinh câu trả lời có thể ưu tiên văn phong quen thuộc hoặc câu trả lời dài hơn. Chênh lệch điểm ở q14 cho thấy cách diễn đạt có thể ảnh hưởng đến kết quả chấm.
5. Bootstrap theo cặp, 1.000 mẫu, mỗi mẫu rút lại 25 câu. Khoảng tin cậy 95% cho chênh lệch accuracy so với flat, tính bằng điểm phần trăm: agentic −6 đến +6, wiki −30 đến −4, graph −26,05 đến −3,95 và hybrid −14,05 đến −2. Khoảng của agentic chứa 0.

Giới hạn: 25 câu, một lượt hoàn chỉnh và chỉ một câu conflict. Giá là ước tính theo giá niêm yết OpenRouter, 0,10 USD input và 0,50 USD output mỗi triệu token, chưa tính chi phí judge hoặc các lượt thử trước khi chốt cấu hình.

## 8. Khuyến nghị

Với tài liệu SDK của công ty, tôi sẽ bắt đầu bằng flat RAG với chunk theo heading. Nó đạt 88% accuracy, dùng một lời gọi mỗi câu và có chi phí thấp nhất trong các hệ thống có retrieval. Tôi sẽ đo lại agentic trên nhiều câu hỏi nối nhiều thành phần và chấm độc lập, vì chênh lệch ở nhóm này phụ thuộc vào q14. Nếu thường xuyên phải đối chiếu tài liệu mâu thuẫn, tôi sẽ thử compiled wiki cho nhóm đó vì nó nêu đúng hai phía ở q11.
