/* Ask Biblica panel: its labels in English and Vietnamese (P8.3d, P8.3f). */
import { UILANG } from '../i18n.js';

export const T = {
  en: {
    title: 'Ask Biblica', hideChat: 'Hide Ask Biblica', full: 'Full width', dock: 'Back to the side panel', newc: 'New conversation', send: 'Send', stop: 'Stop', copy: 'Copy', copied: 'Answer copied',
    ph: 'Ask Biblica anything', phTip: 'Ask about a verse, a Greek word, an author or a topic (Enter to send, Shift+Enter for a new line)',
    hello: 'Ask a question about Mark or Matthew. The assistant searches about 520 commentaries, reads the passages, and cites author, title and printed page. Click a citation to see the PDF page.',
    ex: ['What do commentators say about the “messianic secret” in Mk 8:27-30?', 'αὐτομάτη in Mk 4:28: how is it explained?', 'Who disagrees that the rock in Mt 16:18 is Peter himself?'],
    starting: 'Starting…', thinking: 'Thinking…', searching: 'Searching the library', reading: 'Reading', positions: 'Comparing positions',
    word_study: 'Word study', passage_map: 'Mapping the books on', bible_text: 'Reading the Bible text', citing: 'Building a citation', tool: 'Using',
    queue: n => `Waiting in the queue: position ${n}`, stopped: 'Stopped.', timeout: 'No complete answer in time.', failed: 'The answer failed',
    model: 'Model', secs: 's', first: 'first words', tools: 'tool calls', preview: 'PDF preview', hide: 'Hide preview', show: 'Show preview',
    openReader: 'Open in Reader', openPdf: 'Open PDF ↗', prev: '‹ Prev', next: 'Next ›', close: 'Close',
    pickCite: 'Click a citation in an answer to see its PDF page here.', noPdf: 'No PDF page for this source: the text is shown instead.',
    noBox: 'No block positions for this page.', boxOk: 'The outlined block is the cited passage.', loading: 'Loading…',
    foot: 'Answers come from Claude (Anthropic) reading the Biblica library through read-only tools. Check every quotation against the PDF before citing it.',
    confirmNew: 'Start a new conversation? The current one stays on this device until you clear it.', lang: 'Language', you: 'You', asst: 'Biblica',
    busy: 'Still answering: wait or press Stop.', page: 'p.', pdf: 'pdf',
    reconnecting: 'Connection lost: reconnecting… (the answer keeps going on the server)', resuming: 'Getting the answer back…',
    gone: 'This answer is no longer on the server (it was restarted, or the answer is older than 30 minutes). Please ask again.',
    behind: 'Waiting for the previous answer in this conversation…', queuedMsg: 'Will be sent when the current answer ends', queuedToast: 'Your question will be sent when the current answer ends',
    writing: 'Writing the answer…', step: 'Step', thinkingShort: 'thinking…',
  },
  vi: {
    title: 'Hỏi Biblica', hideChat: 'Ẩn Hỏi Biblica', full: 'Mở rộng toàn trang', dock: 'Thu về bảng bên cạnh', newc: 'Cuộc trò chuyện mới', send: 'Gửi', stop: 'Dừng', copy: 'Sao chép', copied: 'Đã sao chép câu trả lời',
    ph: 'Hỏi Biblica bất cứ điều gì', phTip: 'Hỏi về một câu Kinh Thánh, một từ Hy Lạp, một tác giả hay một chủ đề (Enter để gửi, Shift+Enter để xuống dòng)',
    hello: 'Hãy đặt câu hỏi về Tin Mừng Máccô hoặc Mátthêu. Trợ lý tìm trong khoảng 520 sách chú giải, đọc các đoạn liên quan và trích dẫn tác giả, tựa sách, số trang in. Bấm vào một trích dẫn để xem trang PDF.',
    ex: ['Ý nghĩa của "bí mật Đấng Messia" trong Mc 8,27-30?', 'Các nhà chú giải nói gì về αὐτομάτη trong Mc 4,28?', 'Ai không đồng ý rằng "tảng đá" trong Mt 16,18 là chính Phêrô?'],
    starting: 'Đang khởi động…', thinking: 'Đang suy nghĩ…', searching: 'Đang tìm trong thư viện', reading: 'Đang đọc', positions: 'Đang so sánh quan điểm',
    word_study: 'Đang tra từ', passage_map: 'Đang tìm sách bàn về', bible_text: 'Đang đọc bản văn Kinh Thánh', citing: 'Đang tạo trích dẫn', tool: 'Đang dùng',
    queue: n => `Đang chờ trong hàng: vị trí ${n}`, stopped: 'Đã dừng.', timeout: 'Không có câu trả lời đầy đủ kịp thời.', failed: 'Không trả lời được',
    model: 'Mô hình', secs: 'giây', first: 'chữ đầu', tools: 'lần gọi công cụ', preview: 'Xem trang PDF', hide: 'Ẩn trang PDF', show: 'Hiện trang PDF',
    openReader: 'Mở trong Reader', openPdf: 'Mở PDF ↗', prev: '‹ Trước', next: 'Sau ›', close: 'Đóng',
    pickCite: 'Bấm vào một trích dẫn trong câu trả lời để xem trang PDF ở đây.', noPdf: 'Nguồn này không có trang PDF: hiển thị bản văn.',
    noBox: 'Trang này không có vị trí khối.', boxOk: 'Khối được viền là đoạn được trích.', loading: 'Đang tải…',
    foot: 'Câu trả lời do Claude (Anthropic) soạn khi đọc thư viện Biblica qua các công cụ chỉ-đọc. Hãy kiểm tra mọi trích dẫn với bản PDF trước khi dùng.',
    confirmNew: 'Bắt đầu cuộc trò chuyện mới? Cuộc hiện tại vẫn lưu trên máy này.', lang: 'Ngôn ngữ', you: 'Bạn', asst: 'Biblica',
    busy: 'Đang trả lời: xin chờ hoặc bấm Dừng.', page: 'tr.', pdf: 'pdf',
    reconnecting: 'Mất kết nối: đang kết nối lại… (máy chủ vẫn tiếp tục soạn câu trả lời)', resuming: 'Đang lấy lại câu trả lời…',
    gone: 'Câu trả lời này không còn trên máy chủ (máy chủ đã khởi động lại, hoặc đã quá 30 phút). Xin hỏi lại.',
    behind: 'Đang chờ câu trả lời trước trong cuộc trò chuyện này…', queuedMsg: 'Sẽ gửi khi câu trả lời hiện tại xong', queuedToast: 'Câu hỏi của bạn sẽ được gửi khi câu trả lời hiện tại xong',
    writing: 'Đang soạn câu trả lời…', step: 'Bước', thinkingShort: 'đang suy nghĩ…',
  },
};
/** a label of the chat panel in the interface language */
export const t = k => (T[UILANG] || T.en)[k];
