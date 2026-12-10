/* Biblica web UI: Vietnamese interface labels (P8.3f). Keys are the English strings the modules pass
   to tr(); {name} placeholders are filled by tr(). Interface chrome only: book text, authors, titles
   and Bible text are never translated. A missing key falls back to the English. */
import { LS } from './state.js';

/** @type {Record<string, string>} */
export const VI = {
  // owner feedback 2026-12-07: result cards, the Read pane, the status line
  'Read': 'Đọc', 'Running': 'Đang hoạt động', 'Operational': 'Hoạt động', 'Version': 'Phiên bản', 'in the main text': 'trong thân bài', 'in a footnote': 'trong cước chú',
  'in quoted scripture': 'trong đoạn Kinh Thánh được trích', 'in a heading': 'trong tiêu đề mục', 'in the bibliography / index': 'trong thư mục / chỉ mục',
  'Where the passage sits in the book': 'Vị trí của đoạn này trong sách',
  '{n} books in the library': '{n} sách trong thư viện', 'Ask Biblica AI': 'Hỏi Biblica AI',
  'The text of this page as Biblica reads it; the reading can have errors. Select words to ask Biblica AI about them.': 'Bản văn của trang này theo Biblica đọc được, có thể xảy ra lỗi nhận diện chữ. Bôi chọn chữ để hỏi Biblica AI.', 'Page {n}': 'Trang {n}', 'Hide the Read pane': 'Ẩn khung Đọc',
  // P5.11 Library sources
  'Library sources': 'Nguồn sách', 'OneDrive library': 'Kho OneDrive', 'In the library': 'Đã có trong thư viện', 'In progress': 'Đang xử lý',
  'Skipped (other copy)': 'Bỏ qua (giữ bản khác)', 'Triaged': 'Đã phân loại', 'Candidate': 'Chờ thêm', 'Not started': 'Chưa xử lý',
  'Not downloaded on the Mac (cloud only)': 'Chưa tải về máy Mac (chỉ trên đám mây)', 'This data release has no library map yet.': 'Bản dữ liệu này chưa có bản đồ kho sách.',
  'The OneDrive library, surveyed {d} without downloading anything. Status: whether each file is in Biblica yet.': 'Kho sách OneDrive, khảo sát ngày {d} mà không tải tệp nào. Trạng thái: tệp đã vào Biblica hay chưa.',
  '{n} files': '{n} tệp', '{n} folders': '{n} thư mục', 'Filter by status': 'Lọc theo trạng thái', 'Name': 'Tên', 'Size': 'Dung lượng',
  'Files · date': 'Số tệp · ngày', 'Status': 'Trạng thái', 'Nothing here with this status.': 'Không có mục nào với trạng thái này.',
  'Showing {a} of {b} files.': 'Đang hiện {a} trên {b} tệp.',
  // P8.20 Nguồn sách: the OCR tree (ocrtree.js; the legend words are the Worker's, tools/admin-worker/src/ui/format.ts)
  'On the site': 'Có trên site', 'OCR running': 'Đang OCR', 'Being assembled': 'Đang ghép', 'In the queue': 'Trong hàng đợi', 'Held': 'Giữ lại',
  'OCR running {a}/{b}': 'Đang OCR {a}/{b}', 'High': 'Cao', 'Normal': 'Thường', 'Skip': 'Bỏ qua', 'Normal (default)': 'Thường (mặc định)',
  'As the folder ({p})': 'Theo thư mục ({p})', 'Priority of the folder {f}': 'Ưu tiên của thư mục {f}', 'Priority of {b}': 'Ưu tiên của {b}',
  'running': 'đang chạy', '(no folder)': '(không thư mục)', '{n} pages': '{n} trang', '{n} pages · {m} left': '{n} trang · còn {m} trang',
  'on the site': 'lên site', 'all on the site': 'lên site hết', 'OCR queue': 'Hàng đợi OCR', 'from the always-on admin, {t}': 'từ trang quản trị luôn bật, {t}',
  'Pages per hour': 'Trang mỗi giờ', 'All OCR done': 'OCR xong hết', 'All on the site': 'Lên site hết',
  'not known yet': 'chưa tính được', 'under 1 hour': 'dưới 1 giờ', 'about {n} hours': 'khoảng {n} giờ', 'about {d} days': 'khoảng {d} ngày', 'about {d} days {n} hours': 'khoảng {d} ngày {n} giờ',
  'Estimate: the pages of the books ahead ÷ ({p} pages an hour × {a} accounts) + the wait for the cron (on average {w} h); on the site adds {s} h of assembly. An estimate, not a promise.':
    'Ước tính: trang của các sách đứng trước ÷ ({p} trang/giờ × {a} tài khoản) + chờ cron (trung bình {w} giờ); lên site cộng thêm {s} giờ ghép. Đây là ước tính, không phải cam kết.',
  'Books by folder': 'Sách theo thư mục', 'Open the folder {f}': 'Mở thư mục {f}', 'Close the folder {f}': 'Đóng thư mục {f}',
  'Open a folder with ▸. Choose the priority of a whole folder or of one book: High goes first, Skip is not OCR’d.': 'Bấm ▸ để mở một thư mục. Chọn ưu tiên cho cả thư mục hoặc từng cuốn: Cao đi trước, Bỏ qua thì không OCR.',
  'Find a book or a folder': 'Tìm sách hoặc thư mục', 'No book.': 'Không có sách nào.', 'Saved.': 'Đã lưu.', 'Not saved: {e}': 'Không lưu được: {e}',
  'OCR done {o}, on the site {s}.': 'OCR xong {o}, có trên site {s}.', 'Loading the OCR status…': 'Đang tải trạng thái OCR…',
  'The OCR status could not be read: {e}': 'Không đọc được trạng thái OCR: {e}', 'The Cloudflare sign-in has expired: reload the page.': 'Phiên đăng nhập Cloudflare đã hết hạn: tải lại trang.',
  'The OCR status of each book is not available here: it comes from the always-on admin (Cloudflare), which this page reaches when it is opened as /admin on the site.':
    'Trạng thái OCR từng cuốn không có ở đây: dữ liệu đến từ trang quản trị luôn bật (Cloudflare), chỉ có khi mở trang này qua /admin trên site.',
  // P8.26: the one folder tree of Nguồn sách
  'Every folder and book of the OneDrive library: its status, OCR progress and priority, in one tree.': 'Mọi thư mục và sách trong kho OneDrive: trạng thái, tiến độ OCR và ưu tiên, trong một cây thư mục.',
  'Waiting for OCR': 'Chờ OCR', 'Priority': 'Ưu tiên', 'Mixed': 'Khác nhau', 'updated {t}': 'cập nhật {t}',
  '{n} books waiting for OCR · {m} pages left': '{n} sách chờ OCR · còn {m} trang', 'Nothing waiting for OCR here.': 'Không có sách nào chờ OCR ở đây.',
  'OCR status from the always-on admin, {t} · library surveyed {d}': 'Trạng thái OCR lúc {t} · kho khảo sát ngày {d}',
  'Open a folder to see its books. Priority: High goes first, Skip is not OCR’d; on a folder it sets every waiting book in it.': 'Bấm vào thư mục để xem sách bên trong. Ưu tiên: Cao được OCR trước, Bỏ qua thì không OCR; chọn ở thư mục là áp cho mọi sách đang chờ trong đó.',
  'Books found in the folders below': 'Sách tìm thấy trong các thư mục con',
  'Every book: its OCR status and priority by folder, the OCR pipeline, and the OneDrive library.': 'Mọi cuốn sách: trạng thái OCR và ưu tiên theo thư mục, tiến trình OCR, và kho OneDrive.',
  'OCR pipeline details': 'Chi tiết tiến trình OCR', 'Kaggle batches, the GitHub runner, the Mac, engines, recent events': 'lô Kaggle, bộ điều phối GitHub, máy Mac, bộ máy OCR, sự kiện gần đây',
  // P4.40 OCR pipeline status (Library sources card, #/pipeline)
  'OCR pipeline': 'Tiến trình OCR', 'Whole backlog': 'Toàn bộ sách tồn', 'Backlog ETA (estimate)': 'Dự kiến xong toàn bộ (ước tính)',
  'account {n}': 'tài khoản {n}', 'Batch ETA (estimate)': 'Dự kiến xong lô (ước tính)', 'Batch plan': 'Kế hoạch lô', 'Batch queue': 'Hàng đợi các lô', 'Batch': 'Lô', 'Batch {b}': 'Lô {b}',
  'Batch {b} ended ({s}); no batch running': 'Lô {b} đã dừng ({s}); không có lô nào đang chạy',
  'Batch {b} is running but the Kaggle worker has been silent for {d} (it posts every 5 min).': 'Lô {b} đang chạy nhưng máy Kaggle im lặng đã {d} (bình thường cứ 5 phút báo một lần).',
  'At this rate the batch will not finish before Kaggle’s 12-hour cut-off; the rest runs in a later batch.': 'Với tốc độ này lô sẽ không xong trước giờ Kaggle cắt (12 giờ); phần còn lại chạy ở lô sau.',
  'The GitHub runner has been silent for {d} (it posts every 2 h).': 'Bộ điều phối GitHub im lặng đã {d} (bình thường cứ 2 giờ báo một lần).',
  'Books': 'Sách', 'Books done': 'Sách đã xong', 'Books in the library': 'Sách trong thư viện', 'Current book': 'Sách đang chạy',
  'Disk free': 'Ổ đĩa còn trống', 'Done': 'Đã xong', 'Done on Kaggle, not imported yet': 'Kaggle đã xong, chưa nhập', 'Needs review': 'Cần xem lại',
  'Failed': 'Lỗi', 'Processing': 'Đang chạy', 'Pending': 'Chờ xử lý', 'Skipped': 'Bỏ qua', 'Start': 'Bắt đầu', 'Started': 'Bắt đầu', 'End': 'Kết thúc',
  'Engines': 'Bộ máy đọc chữ', 'pages per engine': 'số trang theo bộ máy', 'Speed': 'Tốc độ', 'Speed (last 2 h)': 'Tốc độ (2 giờ qua)',
  'Feed unreachable: showing the data read at {t}.': 'Không đọc được nguồn tin: đang hiện dữ liệu đọc lúc {t}.',
  'From the GitHub runner at {t}.': 'Theo bộ điều phối GitHub lúc {t}.',
  'From the Mac’s ledger at {t}, plus the pages Kaggle has done in batches not imported yet.': 'Theo sổ theo dõi của máy Mac lúc {t}, cộng các trang Kaggle đã làm trong những lô chưa nhập.',
  'GitHub runner': 'Bộ điều phối GitHub', 'Kaggle worker': 'Máy Kaggle', 'Mac': 'Máy Mac', 'Kaggle batch': 'Lô Kaggle', 'Kaggle batch {b}': 'Lô Kaggle {b}',
  'Kaggle batch {b} running': 'Lô Kaggle {b} đang chạy', 'Kaggle cut-off (12 h)': 'Kaggle cắt (12 giờ)', 'Load (1 min)': 'Tải máy (1 phút)',
  'Loading the pipeline status…': 'Đang tải tình trạng OCR…', 'Mac: {n} pages pending': 'Máy Mac: {n} trang chờ xử lý',
  'No batch in the last 12 hours.': 'Không có lô nào trong 12 giờ qua.', 'No batch running': 'Không có lô nào đang chạy', 'no batch running': 'không có lô nào đang chạy',
  'No message from the Mac in the last 12 hours (asleep or off).': 'Máy Mac không gửi tin nào trong 12 giờ qua (đang ngủ hoặc tắt).',
  'No message from the Mac in the last 12 hours: the ledger counts are unknown.': 'Máy Mac không gửi tin nào trong 12 giờ qua: chưa biết số liệu sổ theo dõi.',
  'No page progress from this batch yet (setup, or a run without progress messages).': 'Lô này chưa báo tiến độ trang nào (đang cài đặt, hoặc chạy không có báo tiến độ).',
  'Pages done in this batch': 'Số trang đã xong trong lô', 'Pages done over time': 'Số trang đã xong theo thời gian', 'Pages left': 'Trang còn lại',
  'Pages processed': 'Trang đã xử lý', 'Pending by route': 'Đang chờ theo cách xử lý', 'Recent events': 'Sự kiện gần đây', 'Refresh': 'Làm mới',
  'The pipeline status could not be read: {e}': 'Không đọc được tình trạng OCR: {e}', 'This installation has no pipeline feed.': 'Bản cài đặt này chưa có nguồn tin tiến trình OCR.',
  'Updated {t} · refreshes every hour': 'Cập nhật {t} · tự làm mới mỗi giờ', 'Waiting for the next batch ({n} queued)': 'Chờ lô tiếp theo ({n} lô trong hàng đợi)',
  'Add-books run': 'Lượt thêm sách', 'book {b}': 'sách {b}', 'ended': 'đã dừng', 'finished': 'đã xong', 'passed': 'đã qua', 'in {d}': 'còn {d}',
  'in {d}, at the current Kaggle rate': 'còn {d}, theo tốc độ Kaggle hiện tại', 'last 12 hours, progress beats left out': '12 giờ qua, không kể tin báo nhịp',
  'last seen {d}': 'tin cuối {d}', 'no message in 12 h': 'không có tin trong 12 giờ', 'runner: current {b}, {n} in queue': 'bộ điều phối: lô hiện tại {b}, {n} lô trong hàng đợi',
  'step {s}': 'bước {s}', '{a} of {b} pages': '{a} / {b} trang', '{d} ago': '{d} trước', '{n} failed': '{n} lỗi', '{n} pages waiting': '{n} trang đang chờ',
  '{n} pages/h': '{n} trang/giờ', '{n} pending': '{n} đang chờ',
  'Admin': 'Quản trị',
  // sidebar and shared
  'Main': 'Điều hướng chính', 'Search': 'Tìm kiếm', 'Verse workspace': 'Không gian câu Kinh Thánh', 'Reader': 'Trình đọc',
  'Ask': 'Hỏi', 'Sections': 'Các mục', 'Menu': 'Trình đơn', 'Settings': 'Cài đặt', 'Language': 'Ngôn ngữ', 'Light': 'Sáng', 'Dark': 'Tối', 'Device': 'Theo thiết bị', 'Theme: {now} (click for {next})': 'Giao diện: {now} (bấm để chọn {next})', 'Connecting…': 'Đang kết nối…', 'Ready': 'Sẵn sàng',
  'Loading models…': 'Đang tải mô hình…', '{n} books': '{n} sách', 'Sign out': 'Đăng xuất', 'Report an error': 'Báo lỗi',
  'Search results': 'Kết quả tìm kiếm', 'Loading…': 'Đang tải…', 'Close': 'Đóng', 'Open': 'Mở', 'Cite': 'Trích dẫn',
  'p.': 'tr.', 'n.d.': 'k.r.n.', 'no printed page': 'không có số trang in', 'Citation copied': 'Đã sao chép trích dẫn',
  'Copied: this source has no page numbers': 'Đã sao chép: nguồn này không có số trang', 'Cite failed: ': 'Không trích dẫn được: ',

  // languages, kinds, modes
  'English': 'Tiếng Anh', 'Italiano': 'Tiếng Ý', 'Français': 'Tiếng Pháp', 'Español': 'Tiếng Tây Ban Nha', 'Deutsch': 'Tiếng Đức',
  'Tiếng Việt': 'Tiếng Việt', 'Latin': 'Tiếng Latinh', 'Greek': 'Tiếng Hy Lạp', 'Hebrew': 'Tiếng Hípri',
  'commentary': 'chú giải', 'footnote': 'cước chú', 'quoted scripture': 'Kinh Thánh được trích', 'heading': 'tiêu đề',
  'bibliography / index': 'thư mục / chỉ mục', 'body': 'thân bài', 'paragraph': 'đoạn văn', 'title': 'tựa',
  'Auto': 'Tự động', 'Hybrid (words + meaning)': 'Kết hợp (từ ngữ + ý nghĩa)', 'Exact words': 'Đúng từ ngữ',
  'Meaning only': 'Chỉ theo ý nghĩa', 'Hybrid + reranker (slower)': 'Kết hợp + xếp hạng lại (chậm hơn)',

  // genres (catalog values, shown translated)
  'exegetical': 'chú giải', "translator's handbook": 'cẩm nang cho người dịch', 'patristic': 'giáo phụ',
  'background': 'bối cảnh', 'homiletic': 'giảng thuyết', 'devotional': 'linh đạo', 'study': 'chuyên khảo', 'thesis': 'luận án', 'other': 'khác', 'bible text': 'bản văn Kinh Thánh',
  'patristic catena': 'tuyển tập giáo phụ', 'theological': 'thần học', 'introduction': 'nhập môn', 'reference': 'tra cứu',

  // Search
  'Search the library': 'Tìm trong thư viện',
  'Mc 4,26-34 · αὐτομάτη · regno di Dio · a question in any language': 'Mc 4,26-34 · αὐτομάτη · regno di Dio · một câu hỏi bằng bất kỳ ngôn ngữ nào',
  'Search mode': 'Cách tìm', 'How to search': 'Cách tìm', 'Try:': 'Thử:', 'Filters': 'Bộ lọc', 'on': 'đang bật',
  'Search in': 'Tìm trong', 'Commentary text': 'Bản văn chú giải', 'Footnotes': 'Cước chú', 'Quoted scripture': 'Kinh Thánh được trích',
  'Pericope headings': 'Tiêu đề đoạn văn', 'Bibliography and index': 'Thư mục và chỉ mục',
  'Gospel': 'Tin Mừng', 'Any': 'Tất cả', 'Mark': 'Marcô', 'Matthew': 'Matthêu', 'Luke': 'Luca', 'John': 'Gioan', 'Genre': 'Thể loại', 'Author': 'Tác giả',
  'family name, e.g. Marcus': 'họ tác giả, ví dụ Marcus', 'Year': 'Năm', 'from': 'từ', 'to': 'đến', 'Year from': 'Từ năm', 'Year to': 'Đến năm',
  'Results': 'Kết quả', 'Clear filters': 'Xoá bộ lọc', 'Group': 'Nhóm', 'List': 'Danh sách', 'By book': 'Theo sách', 'By verse': 'Theo câu',
  'Sort': 'Sắp xếp', 'Relevance': 'Liên quan nhất', 'Oldest': 'Cũ nhất', 'Newest': 'Mới nhất',
  'One box for every kind of query.': 'Một ô cho mọi kiểu tìm kiếm.',
  'A Bible reference in any style: {ex}. Add words to search inside the passages that cite it.': 'Một câu Kinh Thánh theo bất kỳ cách viết nào: {ex}. Thêm từ ngữ để tìm trong các đoạn trích dẫn câu đó.',
  'Greek or Hebrew, with or without accents: {ex}.': 'Tiếng Hy Lạp hoặc Hípri, có hay không có dấu: {ex}.',
  "An exact phrase in quotes, a topic, an author's idea, or a question in Vietnamese, Italian, English…": 'Một cụm từ chính xác trong ngoặc kép, một chủ đề, ý tưởng của một tác giả, hoặc một câu hỏi bằng tiếng Việt, tiếng Ý, tiếng Anh…',
  'Searching…': 'Đang tìm…', '(the model is still loading, about 20 s)': '(mô hình vẫn đang tải, khoảng 20 giây)',
  'Loading the search models (about 20 s after start)… the search runs as soon as they are ready.': 'Đang tải mô hình tìm kiếm (khoảng 20 giây sau khi khởi động)… việc tìm sẽ chạy ngay khi mô hình sẵn sàng.',
  'Bible reference': 'Câu Kinh Thánh', 'Open verse workspace →': 'Mở không gian câu Kinh Thánh →',
  'searching “{q}” in the passages that cite it': 'tìm “{q}” trong các đoạn trích dẫn câu này',
  'passages that cite or comment it, best first': 'các đoạn trích dẫn hoặc chú giải câu này, phù hợp nhất trước',
  'Greek · accents and breathings ignored': 'Hy Lạp · bỏ qua dấu và hơi thở', 'Exact phrase': 'Cụm từ chính xác',
  'all forms of {w} · {n} in the library': 'mọi dạng của {w} · {n} trong thư viện', 'only {w}': 'chỉ {w}',
  '{n} passages': '{n} đoạn', '{n} passage': '{n} đoạn', 'in {n} books': 'trong {n} sách', 'mode': 'chế độ',
  'Not found in the library. Try other words, another language, or the mode “Meaning only”.': 'Không tìm thấy trong thư viện. Hãy thử từ ngữ khác, ngôn ngữ khác, hoặc chế độ “Chỉ theo ý nghĩa”.',
  'No reference found in the passage': 'Không thấy câu Kinh Thánh nào trong đoạn', 'Open the verse workspace': 'Mở không gian câu Kinh Thánh',
  'no page numbers (DOCX)': 'không có số trang (DOCX)', 'Copy the footnote': 'Sao chép cước chú', 'at line': 'tại dòng',

  // Reader
  'Open a passage from Search or the Verse workspace to read it here in the original PDF.': 'Mở một đoạn từ Tìm kiếm hoặc Không gian câu Kinh Thánh để đọc tại đây trong bản PDF gốc.',
  '← Back to search': '← Quay lại tìm kiếm', 'Last page you read →': 'Trang bạn đọc gần nhất →', 'Opening the book…': 'Đang mở sách…',
  'This book has no PDF here: its text is shown instead.': 'Sách này không có PDF ở đây: hiển thị bản văn thay thế.',
  'Pages': 'Trang', 'Previous page (←)': 'Trang trước (←)', 'Previous page': 'Trang trước', 'Printed page': 'Số trang in', 'PDF page': 'Trang PDF',
  'Next page (→)': 'Trang sau (→)', 'Next page': 'Trang sau', 'Zoom out (−)': 'Thu nhỏ (−)', 'Zoom out': 'Thu nhỏ', 'Fit width': 'Vừa chiều ngang',
  'Zoom in (+)': 'Phóng to (+)', 'Zoom in': 'Phóng to', 'Back to the passage found by the search': 'Quay lại đoạn tìm được',
  'Passage': 'Đoạn', 'The text of this page (OCR or text layer), to copy or report a word': 'Bản văn của trang này (OCR hoặc lớp chữ), để sao chép hoặc báo lỗi một từ',
  'Text': 'Bản văn', 'Report an error in this page': 'Báo lỗi trong trang này', 'Report': 'Báo lỗi',
  'The whole PDF in a new tab': 'Cả bản PDF trong thẻ mới', 'PDF pages': 'Các trang PDF', 'Page tools': 'Công cụ trang',
  'Citation': 'Trích dẫn', 'Citation style': 'Kiểu trích dẫn', 'Biblicum (PBI)': 'Biblicum (Học viện Kinh Thánh)', 'Text of this page': 'Bản văn của trang này',
  'Show the blocks the pipeline found (click one to report it)': 'Hiện các khối hệ thống nhận ra (bấm vào một khối để báo lỗi)',
  'No printed page {v} in this book': 'Sách này không có trang in số {v}', 'Report an error on {pg}': 'Báo lỗi ở {pg}',
  'Downloading the PDF from the shared folder: {a} of {b}': 'Đang tải PDF từ thư mục chia sẻ: {a} / {b}',
  'Once only: the book is kept in the PDF cache.': 'Chỉ một lần: sách được giữ trong bộ nhớ đệm PDF.',
  'The PDF of this book cannot be shown here ({why}). Its text is shown instead.': 'Không thể hiển thị PDF của sách này ở đây ({why}). Hiển thị bản văn thay thế.',
  'not found': 'không tìm thấy',
  'Large book ({mb}): pages are read from the shared folder as you turn them.': 'Sách lớn ({mb}): các trang được đọc từ thư mục chia sẻ khi bạn lật trang.',
  'This page could not be shown.': 'Không thể hiển thị trang này.', 'Try again': 'Thử lại',
  'No block positions for this page.': 'Trang này không có vị trí khối.', 'Block positions do not match this page (rotated).': 'Vị trí khối không khớp với trang này (trang bị xoay).',
  'The passage found by the search': 'Đoạn tìm được', 'click to report an error in it': 'bấm để báo lỗi trong khối này',
  'This source is a {k} file without page numbers': 'Nguồn này là tệp {k} không có số trang', 'No page numbers': 'Không có số trang',
  'Previous lines (←)': 'Các dòng trước (←)', '‹ Prev': '‹ Trước', 'lines {a}–{z} of {n}': 'dòng {a}–{z} / {n}', 'Next lines (→)': 'Các dòng sau (→)', 'Next ›': 'Sau ›',
  'No PDF page to show: this source is a {k} file.': 'Không có trang PDF để hiển thị: nguồn này là tệp {k}.',
  'Original text layer': 'Lớp chữ gốc', 'OCR': 'OCR', 'OCR + Claude': 'OCR + Claude', 'Digital text (DOCX)': 'Văn bản số (DOCX)',
  'Text source unknown': 'Không rõ nguồn bản văn', 'OCR checked by Claude': 'OCR được Claude kiểm tra',
  'This page was flagged for review ({why}): check the PDF before quoting': 'Trang này được đánh dấu cần xem lại ({why}): hãy kiểm tra PDF trước khi trích dẫn',
  'check against the PDF': 'đối chiếu với PDF',
  'Text read by {src}: OCR can misread words, accents and verse numbers. Check the PDF before quoting.': 'Bản văn do {src} đọc: OCR có thể đọc sai từ, dấu và số câu. Hãy kiểm tra PDF trước khi trích dẫn.',
  'Publisher': 'Nhà xuất bản', 'Edition': 'Ấn bản', 'Page flags': 'Đánh dấu trang', 'Source': 'Nguồn',
  '{n} pdf pages, {p} with a printed number': '{n} trang pdf, {p} trang có số in',
  'Full note': 'Cước chú đầy đủ', 'Short note': 'Cước chú rút gọn', 'Copy full': 'Sao chép bản đầy đủ', 'Copy short': 'Sao chép bản rút gọn',
  'Bibliography entry': 'Mục thư mục', 'Copy bibliography': 'Sao chép mục thư mục', 'Missing in the catalog:': 'Thiếu trong danh mục:',
  'This page has no text (blank page, image, or not read yet).': 'Trang này không có chữ (trang trắng, hình ảnh, hoặc chưa được đọc).',
  'Footnote': 'Cước chú', 'Pericope': 'Đoạn Tin Mừng', 'Bibliography': 'Thư mục', 'Index': 'Chỉ mục', 'Contents': 'Mục lục', 'Caption': 'Chú thích hình', 'Table': 'Bảng',

  // error report
  'Report a text error': 'Báo lỗi bản văn',
  'Select words in the text (Text), or tick “Show the blocks” and click one on the page, then report. Or report the whole page.': 'Chọn từ trong bản văn (Bản văn), hoặc đánh dấu “Hiện các khối” rồi bấm vào một khối trên trang, sau đó báo lỗi. Hoặc báo lỗi cả trang.',
  'Selected text': 'Đoạn đã chọn', 'What is wrong': 'Lỗi gì', 'Correction (optional)': 'Sửa lại (không bắt buộc)', 'What the PDF says': 'Bản PDF ghi gì',
  'Note (optional)': 'Ghi chú (không bắt buộc)', 'Send report': 'Gửi báo lỗi', 'Cancel': 'Huỷ',
  'Saved on this Mac in {f}, with at most 200 characters of the selected text.': 'Lưu trên máy Mac này trong {f}, kèm tối đa 200 ký tự của đoạn đã chọn.',
  'Report an error on this page': 'Báo lỗi ở trang này', '(no text selected: the report is for the whole page)': '(chưa chọn đoạn nào: báo lỗi cho cả trang)',
  'Report saved in ': 'Đã lưu báo lỗi trong ', 'Report failed: ': 'Không gửi được báo lỗi: ', 'Report an error in this block ({t})': 'Báo lỗi trong khối này ({t})',
  'Wrong word or accent': 'Sai từ hoặc dấu', 'Verse number missing': 'Thiếu số câu', 'Wrong reading order': 'Sai thứ tự đọc',
  'Wrong type (footnote, heading, quote…)': 'Sai loại (cước chú, tiêu đề, trích dẫn…)', 'Other': 'Khác',

  // PDF source labels and Settings
  'PDF: local book folder': 'PDF: thư mục sách trên máy', 'PDF: cached from the shared folder': 'PDF: bản đệm từ thư mục chia sẻ',
  'PDF: shared folder': 'PDF: thư mục chia sẻ', 'PDF: shared folder, read in parts (large book)': 'PDF: thư mục chia sẻ, đọc từng phần (sách lớn)',
  'Loading settings…': 'Đang tải cài đặt…', 'Settings are available only on the Mac that runs Biblica.': 'Cài đặt chỉ dùng được trên máy Mac chạy Biblica.',
  'PDF source': 'Nguồn PDF',
  "The Reader shows the original PDF page. It reads the PDF from the local book folders when they are on this Mac{found}{off}, otherwise from <b>one shared OneDrive or SharePoint folder</b>. Paste the folder's link, shared as <i>Anyone with the link can view</i>. A book is fetched only when you open it.": 'Trình đọc hiển thị trang PDF gốc. Nó đọc PDF từ các thư mục sách trên máy Mac này nếu có{found}{off}, nếu không thì từ <b>một thư mục OneDrive hoặc SharePoint được chia sẻ</b>. Dán liên kết của thư mục, được chia sẻ ở chế độ <i>Bất kỳ ai có liên kết đều xem được</i>. Mỗi sách chỉ được tải khi bạn mở nó.',
  'found:': 'tìm thấy:', 'none found': 'không tìm thấy', 'switched off by BIBLICA_NO_LOCAL_PDFS': 'đã tắt bởi BIBLICA_NO_LOCAL_PDFS',
  'Folder link': 'Liên kết thư mục', 'Saved: {l} (paste a new link to replace it)': 'Đã lưu: {l} (dán liên kết mới để thay)',
  'Test': 'Kiểm tra', 'Save': 'Lưu', 'Remove link': 'Xoá liên kết',
  'The link gives access to the folder: it is kept only in {f} on this Mac, never in the repo or the logs.': 'Liên kết cho phép truy cập thư mục: nó chỉ được giữ trong {f} trên máy Mac này, không bao giờ trong kho mã hay nhật ký.',
  'Use': 'Dùng', 'Local book folders first, then the shared folder': 'Thư mục sách trên máy trước, sau đó thư mục chia sẻ',
  'The shared folder only (test)': 'Chỉ thư mục chia sẻ (thử nghiệm)', 'Local book folders only': 'Chỉ thư mục sách trên máy', 'Last error:': 'Lỗi gần nhất:',
  'PDF cache': 'Bộ nhớ đệm PDF',
  'Books below {n} MB are downloaded whole once; bigger books are read in parts (HTTP Range) as you turn the pages. The least recently used books are removed above the cap.': 'Sách dưới {n} MB được tải trọn một lần; sách lớn hơn được đọc từng phần (HTTP Range) khi bạn lật trang. Khi vượt giới hạn, các sách lâu không dùng nhất sẽ bị xoá.',
  'Folder': 'Thư mục', 'Used': 'Đã dùng', '{a} of {b} GB': '{a} / {b} GB', 'Cap (GB)': 'Giới hạn (GB)', 'Save cap': 'Lưu giới hạn',
  'Updates': 'Cập nhật', 'App version': 'Phiên bản ứng dụng', 'Data version': 'Phiên bản dữ liệu', 'Updater': 'Trình cập nhật',
  'not installed on this machine': 'chưa cài trên máy này', 'last check {t}': 'kiểm tra lần cuối {t}', 'Check for updates': 'Kiểm tra cập nhật',
  'Last request: {t}': 'Yêu cầu gần nhất: {t}', 'Asked: the updater checks within a few seconds.': 'Đã gửi yêu cầu: trình cập nhật sẽ kiểm tra trong vài giây.',
  'Updating Biblica ({what} {v})…': 'Đang cập nhật Biblica ({what} {v})…', 'data': 'dữ liệu', 'Data': 'Dữ liệu', 'app': 'ứng dụng', 'Details': 'Chi tiết',
  'idle': 'nghỉ', 'checking': 'đang kiểm tra', 'downloading': 'đang tải', 'testing': 'đang tự kiểm tra', 'waiting_chat': 'chờ trợ lý trả lời xong', 'applying': 'đang áp dụng',
  'Opening the link and listing the folder…': 'Đang mở liên kết và liệt kê thư mục…', 'Settings saved': 'Đã lưu cài đặt', 'Link removed': 'Đã xoá liên kết', 'Cap saved': 'Đã lưu giới hạn',
  'The link works.': 'Liên kết hoạt động.', 'The link opened, but no PDF matches a library book.': 'Liên kết mở được, nhưng không có PDF nào khớp với sách trong thư viện.',
  'listed in {s} s': 'liệt kê trong {s} giây', 'Files': 'Tệp', '{n} ({p} PDFs) in {f} subfolders': '{n} ({p} PDF) trong {f} thư mục con',
  'Matched to library books': 'Khớp với sách trong thư viện', '{n} by file name only': '{n} chỉ theo tên tệp',
  'Library books not in the folder': 'Sách thư viện không có trong thư mục', 'PDFs not in the library': 'PDF không có trong thư viện', 'so far': 'cho đến giờ',
  'Same name, different size': 'Cùng tên, khác kích thước',
  'Listing stopped once every library book was found ({n} folders listed, commentary folders first); the rest of the folder was not read.': 'Ngừng liệt kê khi đã tìm thấy mọi sách của thư viện ({n} thư mục đã liệt kê, thư mục chú giải trước); phần còn lại của thư mục chưa được đọc.',

  // Verse workspace
  'Type a verse or a pericope (any style: {ex}) to see the Greek, Latin and English texts side by side and every book that discusses it.': 'Gõ một câu hoặc một đoạn Kinh Thánh (cách viết nào cũng được: {ex}) để xem song song bản Hy Lạp, Latinh, Anh và mọi sách bàn về đoạn đó.',
  '{n} books cite or comment it': '{n} sách trích dẫn hoặc chú giải', '(first 200)': '(200 sách đầu)',
  'Books by genre': 'Sách theo thể loại', 'View by': 'Xem theo', 'Versions': 'Bản Kinh Thánh', 'Choose at least one version': 'Chọn ít nhất một bản', 'Click a Greek or Hebrew word for its lemma and passages.': 'Bấm một từ Hy Lạp hoặc Do Thái để xem từ gốc và các đoạn.', 'Authors’ positions →': 'Quan điểm các tác giả →', 'By author': 'Theo tác giả', 'More actions': 'Thêm thao tác', 'More': 'Thêm', 'View': 'Chế độ xem', 'Cite this page': 'Trích dẫn trang này', 'Show the text': 'Xem bản văn', 'Show the PDF': 'Xem PDF', 'One page / two pages': 'Một trang / hai trang', 'Go to a PDF page…': 'Đến trang PDF…', 'PDF page (1 to {n})': 'Trang PDF (1 đến {n})', 'The text of this page as Biblica reads it. Select words to report an error in them.': 'Bản văn của trang này theo Biblica đọc được. Bôi chọn chữ để báo lỗi.', 'Select words in the Text view, or tick “Show the blocks” in Book details and click one on the page, then report. Or report the whole page.': 'Bôi chọn chữ trong chế độ Bản văn, hoặc đánh dấu “Hiện các khối” trong Thông tin sách rồi bấm một khối trên trang, sau đó báo lỗi. Hoặc báo lỗi cả trang.', 'Cite: copy the footnote': 'Trích dẫn: sao chép chú thích', 'One passage per author: their positions': 'Mỗi tác giả một đoạn: quan điểm của họ', 'One passage per author, ranked by relevance to the query, not by agreement: read each to see who holds, qualifies or rejects it.': 'Mỗi tác giả một đoạn, xếp theo mức liên quan tới câu tìm, không theo sự đồng ý: hãy đọc từng đoạn để biết ai ủng hộ, điều chỉnh hay bác bỏ.', 'Biblica AI history': 'Lịch sử Biblica AI', 'Conversations are saved on the Biblica server to improve the app.': 'Các cuộc trò chuyện được lưu trên máy chủ Biblica để cải thiện ứng dụng.', 'History is off in this browser: new questions are not saved and cannot get feedback.': 'Đã tắt lưu lịch sử trên trình duyệt này: câu hỏi mới không được lưu và không thể góp ý.', 'Do not save my history': 'Không lưu lịch sử của tôi', 'The other settings are available only on the Mac that runs Biblica.': 'Các cài đặt khác chỉ có trên máy chạy Biblica.', 'Settings and language': 'Cài đặt và ngôn ngữ', 'SBL Greek New Testament': 'Tân Ước Hy Lạp SBL', 'Septuagint (Brenton)': 'Bản Bảy Mươi (Brenton)', 'Clementine Vulgate': 'Vulgata Clementina', 'By year': 'Theo năm', 'Positions': 'Quan điểm', 'Search all passages →': 'Tìm mọi đoạn →',
  'Compare': 'So sánh', 'Compare · {n} chosen': 'So sánh · đã chọn {n}', 'Compare takes at most 4 books': 'So sánh tối đa 4 sách',
  'Bible text not found for this reference.': 'Không tìm thấy bản văn Kinh Thánh cho câu này.', 'Bible texts': 'Các bản văn Kinh Thánh',
  '(click a word for its lemma and passages)': '(bấm vào một từ để xem từ gốc và các đoạn)', 'Versions:': 'Bản dịch:',
  'matched {f} as lemma of {l}': 'khớp {f} là dạng của từ gốc {l}', 'Word study of {w}…': 'Đang tra từ {w}…', 'Word study': 'Tra cứu từ',
  '{c} occurrences in {p} passages · {f} forms': '{c} lần xuất hiện trong {p} đoạn · {f} dạng',
  'No lemma known for {w}: passages match this form, accents ignored.': 'Chưa biết từ gốc của {w}: các đoạn khớp với dạng này, bỏ qua dấu.',
  '{c} occurrences in {p} passages: search this form only': '{c} lần xuất hiện trong {p} đoạn: chỉ tìm dạng này',
  'no page': 'không có trang', 'Forms in the library': 'Các dạng trong thư viện', '(top {n} of {t})': '({n} dạng đầu trong {t})',
  'No passages.': 'Không có đoạn nào.', 'Search all passages for {w} →': 'Tìm mọi đoạn về {w} →', 'line': 'dòng',
  'Choose for Compare (2 to 4 books)': 'Chọn để so sánh (2 đến 4 sách)', '{n} refs': '{n} lần trích',
  'Tick 2 to 4 books in {a} or {b} (the box before each title), then come back here to read their passages on {ref} side by side.': 'Đánh dấu 2 đến 4 sách trong {a} hoặc {b} (ô trước mỗi tựa sách), rồi quay lại đây để đọc song song các đoạn của chúng về {ref}.',
  'Chosen:': 'Đã chọn:', 'Loading {n} books…': 'Đang tải {n} sách…',
  'The passages of each book that cite or comment {ref} (verse index), best first, shown in reading order; bibliography and index pages are left out.': 'Các đoạn của mỗi sách trích dẫn hoặc chú giải {ref} (theo chỉ mục câu), phù hợp nhất trước, hiển thị theo thứ tự đọc; bỏ qua các trang thư mục và chỉ mục.',
  '{n} passages cite it': '{n} đoạn trích dẫn', 'Remove': 'Bỏ',
  'No passage of this book cites {ref} outside its bibliography and index.': 'Không có đoạn nào của sách này trích dẫn {ref} ngoài phần thư mục và chỉ mục.',
  'Chosen in Positions': 'Đã chọn trong Quan điểm', 'no page numbers': 'không có số trang', 'Open in Reader': 'Mở trong Trình đọc',
  'Claim or idea on {ref}': 'Luận điểm hay ý tưởng về {ref}', "e.g. the seed grows by itself, without the farmer's work": 'ví dụ: hạt giống tự mọc lên, không do công người gieo',
  'Claim': 'Luận điểm', 'Authors': 'Tác giả', '{n} authors': '{n} tác giả', 'Find positions': 'Tìm quan điểm',
  'One passage per author: first those that comment this passage, then those that cite it, then citations in passing; passages from outside the range only when too few authors treat it (each is marked). The rank is relevance to the claim, not agreement: read each passage to see who holds, qualifies or rejects it. For a classified answer (agree / disagree / different reading), use Ask.': 'Mỗi tác giả một đoạn: trước hết các đoạn chú giải đoạn này, rồi các đoạn trích dẫn nó, rồi những trích dẫn thoáng qua; chỉ lấy đoạn ngoài phạm vi khi quá ít tác giả bàn đến (có đánh dấu). Thứ hạng là mức liên quan đến luận điểm, không phải mức đồng ý: hãy đọc từng đoạn để biết ai giữ, điều chỉnh hay bác bỏ luận điểm. Để có câu trả lời phân loại (đồng ý / không đồng ý / cách đọc khác), hãy dùng Hỏi.',
  'Finding one passage per author…': 'Đang tìm mỗi tác giả một đoạn…', 'Loading the search models…': 'Đang tải mô hình tìm kiếm…',
  'comments this passage': 'chú giải đoạn này', 'cites it': 'trích dẫn', 'cites it in passing': 'trích dẫn thoáng qua', 'outside the range': 'ngoài phạm vi',
  'Added because too few authors cite or comment this range': 'Được thêm vì quá ít tác giả trích dẫn hoặc chú giải phạm vi này', 'Matched:': 'Khớp:',
  'Not found in the library: no passage citing {ref} matches this claim. Try other words or another language.': 'Không tìm thấy trong thư viện: không có đoạn nào trích dẫn {ref} khớp với luận điểm này. Hãy thử từ ngữ hoặc ngôn ngữ khác.',
  'Compare chosen ({n}) →': 'So sánh các sách đã chọn ({n}) →', 'The pericope this passage comments': 'Đoạn Tin Mừng mà đoạn này chú giải', 'on {ref}': 'về {ref}',
  'No book in the library cites this passage.': 'Không có sách nào trong thư viện trích dẫn đoạn này.', 'No dated books.': 'Không có sách nào ghi năm.',
  'Timeline · {n} dated books': 'Dòng thời gian · {n} sách có ghi năm', 'Books from {a} to {b}': 'Sách từ {a} đến {b}',

  // Ask fallback
  'The Ask chatbot did not load. Reload the page; if it stays like this, ask in Claude Desktop through the Biblica MCP server, then open any page it cites here with the Reader.': 'Trợ lý Hỏi chưa tải được. Hãy tải lại trang; nếu vẫn vậy, hãy hỏi trong Claude Desktop qua máy chủ Biblica MCP, rồi mở các trang được trích dẫn tại đây bằng Trình đọc.',

  // P8.3g layout: workspace, panels, filters popup, spread view, drawer
  'Show the menu': 'Hiện menu', 'Hide the menu': 'Ẩn menu', 'Leave focus mode (Esc)': 'Thoát chế độ tập trung (Esc)',
  'Focus: only the book (F)': 'Tập trung: chỉ hiện sách (F)', 'Biblica AI': 'Biblica AI', 'File': 'File', 'version {n}': 'bản {n}', 'Close the file': 'Đóng file', 'Opening the file…': 'Đang mở file…', 'Slide {n}': 'Slide {n}', 'Download': 'Tải về', 'Ask Biblica AI to change this file: it makes a new version.': 'Nhờ Biblica AI sửa file này: AI tạo một bản mới.', 'Show Biblica AI': 'Hiện Biblica AI',
  'Panes': 'Các khung', 'Search library': 'Tìm trong thư viện', 'Library': 'Thư viện', 'Verse': 'Câu Kinh Thánh', 'Book': 'Sách', 'Drag to resize the results': 'Kéo để đổi độ rộng khung kết quả',
  // citation graph in the book drawer (P7.1, citations.js)
  'Cited by': 'Được trích dẫn bởi', 'This book cites': 'Sách này trích dẫn', 'Citations': 'Trích dẫn',
  'No library book cites this one yet.': 'Chưa có sách nào trong thư viện trích dẫn sách này.',
  'No citations found in this book.': 'Không tìm thấy trích dẫn trong sách này.',
  'Citation graph not available.': 'Chưa có đồ thị trích dẫn.', 'in the library': 'có trong thư viện',
  'citations': 'lần trích', 'books': 'sách', 'Scholars cited most': 'Học giả được trích nhiều nhất', 'Show more': 'Xem thêm',
  'Found by rules in footnotes and bibliographies; check the page.': 'Tìm bằng luật trong chú thích và thư mục; hãy kiểm tra trang.',
  'Drag to resize (double-click: default width)': 'Kéo để đổi độ rộng (bấm đúp: độ rộng mặc định)', 'nothing': 'không có gì',
  '{n} results': '{n} kết quả', 'Hide the results (the book takes the space)': 'Ẩn kết quả (sách chiếm chỗ)', 'Hide the results': 'Ẩn kết quả',
  'Search mode, where to search, Gospel, language, genre, author, year': 'Cách tìm, tìm ở đâu, Tin Mừng, ngôn ngữ, thể loại, tác giả, năm',
  '{n} active': '{n} đang bật', 'Apply': 'Áp dụng', 'Show or hide the results': 'Hiện hoặc ẩn kết quả', 'Focus mode': 'Chế độ tập trung',
  'Show or hide Biblica AI': 'Hiện hoặc ẩn Biblica AI', 'Close the book': 'Đóng sách', 'Close (Esc)': 'Đóng (Esc)',
  'Select words to report an error in them.': 'Chọn chữ để báo lỗi trong đó.', 'Book details': 'Thông tin sách',
  'Click a result to read its page here, in the original PDF.': 'Bấm vào một kết quả để đọc trang đó ngay tại đây, trong bản PDF gốc.',
  'Two pages side by side (click: one page)': 'Hai trang cạnh nhau (bấm: một trang)', 'One page (click: two pages side by side)': 'Một trang (bấm: hai trang cạnh nhau)',
  'Citation, text of this page, report an error, book details': 'Trích dẫn, bản văn của trang, báo lỗi, thông tin sách',
  'Citation, report an error, book details': 'Trích dẫn, báo lỗi, thông tin sách', 'Open the whole PDF': 'Mở cả file PDF',
  'Load more passages': 'Xem thêm kết quả', 'End of the results ({n} passages).': 'Hết kết quả ({n} đoạn).',
  'Refine the query or the filters to see others.': 'Hãy thu hẹp câu tìm hoặc bộ lọc để xem các đoạn khác.',
  // P8.3q: three independent panes (results, Reader, Ask); authors and books left out of a search
  'Hide the book (the other panes take the space)': 'Ẩn sách (các khung khác chiếm chỗ)', 'Hide the book': 'Ẩn sách', 'Show the book': 'Hiện sách',
  'Search mode, where to search, Gospel, language, genre, author, year, authors and books left out': 'Cách tìm, tìm ở đâu, Tin Mừng, ngôn ngữ, thể loại, tác giả, năm, tác giả và sách bị loại trừ',
  'Not by': 'Trừ tác giả', 'Not in': 'Trừ sách', 'Leave out authors': 'Loại trừ tác giả', 'Leave out books': 'Loại trừ sách',
  'family names, comma-separated, e.g. Marcus, Gundry': 'họ tác giả, cách nhau bằng dấu phẩy, vd. Marcus, Gundry',
  'No book left out. Use ⊘ on a result to leave its book or author out.': 'Chưa loại trừ sách nào. Bấm ⊘ trên một kết quả để loại trừ sách hoặc tác giả của nó.',
  // P8.3r: the menu's pane switches
  'Show or hide the {p} pane (Alt+{n})': 'Hiện hoặc ẩn khung {p} (Alt+{n})',
  'At least one pane stays open': 'Phải giữ ít nhất một khung', 'Narrow screen: {p} hidden to make room': 'Màn hình hẹp: đã ẩn {p} để có chỗ',
  'Hide the Search pane': 'Ẩn khung Tìm kiếm', 'Hide the Results pane': 'Ẩn khung Kết quả', 'Hide the Book pane': 'Ẩn khung Sách',
  'Leave out…': 'Loại trừ…', 'Leave out this book': 'Loại trừ sách này', 'Leave out every book by {a}': 'Loại trừ mọi sách của {a}', 'Left out: {x}': 'Đã loại trừ: {x}',
};

/* ---------- interface language (P8.3f) ----------
   VI or EN for the interface only (never book text, authors, titles or Bible text). Vietnamese when
   the browser says vi-*, else English; the choice is kept under the key the chat first used (biblica.chat.lang), so one
   toggle drives every page. tr('English text {n}', { n }) looks up the Vietnamese in VI (above). */
export const LS_LANG = 'biblica.chat.lang';
/** @type {'vi' | 'en'} */
export let UILANG = (() => { const v = LS.get(LS_LANG); return v === 'vi' || v === 'en' ? v : ((navigator.language || '').toLowerCase().startsWith('vi') ? 'vi' : 'en'); })();
/** set the interface language and keep it for this browser */
export function setLang(/** @type {'vi' | 'en'} */ l) { UILANG = l; LS.set(LS_LANG, l); }
/**
 * The label in the interface language, with {name} placeholders filled.
 * @param {string} src the English label (the key of VI)
 * @param {Record<string, string | number>} [a]
 */
export function tr(src, a) {
  let o = (UILANG === 'vi' && VI[src]) || src;
  if (a) o = o.replace(/\{(\w+)\}/g, (m, k) => (k in a ? String(a[k]) : m));
  return o;
}
