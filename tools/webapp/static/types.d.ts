/* Types of the web UI (P8.3j): the API answers the front end reads (tools/webapp/server.py) and
   its own state. Dev only: `tsc -p tools/webapp` checks the JSDoc of static/*.js against them;
   the browser never loads this file. Fields the front end does not read are left out. */

/** GET /api/status */
export interface Status {
  books: number;
  models_ready: boolean;
  public?: boolean;
  signed_in?: boolean;
  langs?: Record<string, number>;
  genres?: Record<string, number>;
  [k: string]: unknown;
}

/** GET /api/me (P8.16) */
export interface Me {
  email: string | null;
  role: 'admin' | 'reader';
  beta: string[];
  enforce: boolean;
  local: boolean;
}

/** a search hit (GET /api/search, word study passages) */
export interface Hit {
  chunk_id?: number;
  book_id?: string;
  path?: string;
  author?: string;
  title?: string;
  year?: string | number;
  genre?: string[];
  lang?: string;
  kind?: string;
  snippet?: string;
  pdf_page?: number | null;
  printed_page?: string | null;
  line?: number | null;
  refs?: string[];
  lemma_match?: { form: string; lemma: string }[];
}

/** GET /api/search */
export interface SearchResponse {
  hits: Hit[];
  query?: string;
  mode?: string;
  ref?: string | null;
  text_query?: string;
  note?: string;
  end?: boolean;
  error?: string | null;
  api_s?: number;
  detected?: { kind?: string; also?: string; ref_text?: string };
  lemma?: Record<string, { lemmas: string[]; forms: number }>;
}

/** the search on screen */
export interface SearchState {
  r: SearchResponse;
  p: Record<string, string>;
  ms: number;
  loading?: boolean;
  /** why the last "load more" failed ('' or absent: it did not) */
  moreErr?: string;
}

/** a block of a page with its position (book JSON) */
export interface Block {
  id: string;
  type: string;
  text: string;
  bbox?: [number, number, number, number];
  refs?: string[];
}

/** one page of GET /api/read */
export interface ReadPage {
  pdf_page: number;
  printed_page: string | null;
  markdown: string;
  flags?: string[];
}

/** GET /api/read */
export interface ReadResponse {
  meta?: BookMeta;
  book?: BookMeta;
  pages: ReadPage[];
  prev?: number | null;
  next?: number | null;
  first_pdf?: number;
  last_pdf?: number;
  quality?: Quality;
  geometry?: { width: number; height: number; rotation?: number; route?: string } | null;
  blocks?: Block[];
  hl_blocks?: string[];
  pageless?: boolean;
  lines?: [number, number];
  line?: number;
  n_lines?: number;
  prev_line?: number | null;
  next_line?: number | null;
  markdown?: string;
  chunks?: { markdown: string }[];
}

export interface BookMeta {
  book_id?: string;
  author?: string;
  title?: string;
  year?: string | number;
  volume?: string;
  lang?: string;
  gospel?: string[];
  place?: string;
  publisher?: string;
  edition?: string;
  pages?: number;
  printed_pages?: number;
  pipeline?: string;
  source?: string;
  kind?: string;
  has_pdf?: boolean;
}

export interface Quality {
  source: string;
  weak?: boolean;
  review?: boolean;
  reasons?: string[];
  route?: string;
}

/** GET /api/cite */
export interface CiteResponse {
  short: string;
  style?: 'chicago' | 'biblicum' | 'sbl';
  citation?: { style: string; style_name?: string; full_note: string; short_note: string; bibliography?: string; missing?: string[] };
  pageless?: boolean;
  warning?: string;
  note?: string;
}

/** a chat message kept in the browser */
export interface ChatMessage {
  role: 'user' | 'asst';
  text: string;
  queued?: boolean;
  /** P8.8b: the web switch when the question was sent */
  web?: boolean;
  /** P8.9: the list was scrolled to the top of this answer once (not saved) */
  pinned?: boolean;
  live?: boolean;
  pending?: boolean;
  status?: string;
  steps?: { name: string; detail?: string; res?: string }[];
  cmid?: string;
  /** an answer that failed here and is not saved on the server either */
  lost?: boolean;
  seq?: number;
  q?: string;
  t0?: number;
  turn?: string;
  model?: string;
  /** P8.3l: the answer is in the server's history (feedback possible) */
  saved?: boolean;
  /** P8.3l: this browser's thumbs (1 or -1) and whether the comment was sent */
  fb?: number;
  fbSent?: boolean;
  provider?: string;
  seconds?: number;
  ttft?: number;
  done?: boolean;
  error?: string;
  /** P8.3p: the error is a setup problem (no AI ready, a /command): link to Settings > AI */
  setup?: boolean;
}

/** a page an answer cites (chat/panel.js fixPdf, opened in the workspace Reader) */
export interface CitedPage {
  book: string;
  pdf: number | null;
  line?: number | null;
  hl?: string;
  label?: string;
  cited?: number | null;
  fixed?: boolean;
}

export interface ChatState {
  conv: string | null;
  messages: ChatMessage[];
  busy: boolean;
  turn: string | null;
  info: { model: string; [k: string]: unknown } | null;
  /** P8.3l: this browser asked the server not to save its conversations */
  nosave: boolean;
  /** P8.8b: the "web search" switch: also look in reputable Catholic web sources */
  web: boolean;
  /** P8.9: the history list is open, and its search text */
  hist: boolean;
  histQ: string;
}

declare global {
  interface Window {
    /** theme.js (a classic script in <head>, so the page never flashes the other theme) */
    BiblicaTheme?: {
      get(): 'light' | 'dark' | 'system';
      set(v: 'light' | 'dark' | 'system'): void;
      next(): 'light' | 'dark' | 'system';
    };
  }
}
