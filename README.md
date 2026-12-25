# Biblica app

The web application of **Biblica**, a private research library of Bible commentaries: hybrid
search (words, meaning, Greek and Hebrew, Bible references in any notation), a reader with the
page images, citations, and the "Ask Biblica" assistant. It is served to colleagues at a web
address set at install.

This repository holds **code only**. The library itself (the books, their text, the search
index and the page images) is copyrighted and is never published here; an installation gets it
separately as a signed data package.

## What is here

| Path | What |
|---|---|
| `tools/webapp/` | The server (`server.py`, standard-library HTTP server, a PEP 723 script), the Ask chat (`chat.py`), the PDF source, the static front end (`static/`, ES modules, no build step) and the tests |
| `tools/*.py` | The search code the server imports: `semsearch.py`, `biblica_mcp.py`, `libsearch.py`, `bibleref.py`, `verse_index.py`, `cite.py`, `lemmas.py`, ... |
| `tools/oscompat.py` | What differs between Windows, macOS and Linux |
| `tools/webapp/server.py.lock` | The locked run-time dependencies (uv) |
| `data/` | Reference tables: Bible book abbreviations, versification, pericopes, chunk rules |
| `tools/release/verify.py` | Checks a release: Ed25519 signature of `SHA256SUMS`, then each file's sha256 |
| `tools/release/signing.pub.pem` | The release public key |

## Run

Needs [uv](https://docs.astral.sh/uv/) and [ripgrep](https://github.com/BurntSushi/ripgrep).

```bash
uv run tools/webapp/server.py --self-check      # what is installed and found, as JSON
BIBLICA_DATA=/path/to/data uv run tools/webapp/server.py --port 8770
```

`BIBLICA_DATA` is the data folder (`library/`, `build/index/`, `build/catalog.sqlite`, ...).
Local settings live outside the code, in `~/.config/biblica/` (`%USERPROFILE%\.config\biblica\`
on Windows): `web.json` and, optionally, `chat_about.md` (the "About the library" section of
the assistant's prompt; without it a neutral section is used).

## Releases

A tag `vX.Y.Z` builds `biblica-app-X.Y.Z.zip` and `SHA256SUMS` in GitHub Actions. The
maintainer signs `SHA256SUMS` locally (`SHA256SUMS.sig`); the signing key is never on GitHub.
Check a downloaded release:

```bash
uv run tools/release/verify.py <folder with the zip, SHA256SUMS and SHA256SUMS.sig>
```

## Tests

GitHub Actions runs the unit tests on `windows-latest` and `ubuntu-latest`, the locked install
with `--self-check`, the JSDoc type check and the Playwright journeys. Tests that need the
library or the index skip themselves.

## Licence

All rights reserved, except the open data in `data/`, which keeps its own licences (see `LICENSE`). Issues and pull requests are not accepted.

---

# Ứng dụng Biblica

Đây là ứng dụng web của **Biblica**, một thư viện nghiên cứu riêng gồm các sách chú giải Kinh
Thánh: tìm kiếm kết hợp (theo từ, theo nghĩa, tiếng Hy Lạp và Do Thái, câu Kinh Thánh viết theo
nhiều kiểu), trình đọc kèm ảnh trang sách, trích dẫn, và trợ lý "Hỏi Biblica". Đồng nghiệp truy
cập ứng dụng qua một địa chỉ web được đặt khi cài đặt.

Kho này **chỉ chứa mã nguồn**. Bản thân thư viện (sách, văn bản, chỉ mục tìm kiếm và ảnh trang)
có bản quyền và không bao giờ được đưa lên đây; máy cài đặt nhận dữ liệu riêng, dưới dạng gói dữ
liệu có chữ ký.

## Chạy ứng dụng

Cần [uv](https://docs.astral.sh/uv/) và [ripgrep](https://github.com/BurntSushi/ripgrep).

```bash
uv run tools/webapp/server.py --self-check
BIBLICA_DATA=/đường/dẫn/dữ/liệu uv run tools/webapp/server.py --port 8770
```

Cấu hình riêng của máy nằm ngoài mã nguồn, trong `~/.config/biblica/`
(`%USERPROFILE%\.config\biblica\` trên Windows): `web.json` và, nếu có, `chat_about.md` (phần
"Về thư viện" trong lời nhắc của trợ lý; nếu không có tệp này, ứng dụng dùng một đoạn trung tính).

## Phiên bản phát hành

Mỗi thẻ `vX.Y.Z` tạo `biblica-app-X.Y.Z.zip` và `SHA256SUMS` trên GitHub Actions. Người bảo trì
ký `SHA256SUMS` trên máy của mình (`SHA256SUMS.sig`); khóa ký không bao giờ nằm trên GitHub.
Kiểm tra một bản phát hành đã tải về:

```bash
uv run tools/release/verify.py <thư mục chứa zip, SHA256SUMS và SHA256SUMS.sig>
```

## Bản quyền

Giữ mọi quyền, trừ dữ liệu mở trong `data/` theo giấy phép riêng của nó (xem `LICENSE`). Kho này không nhận issue hay pull request.
