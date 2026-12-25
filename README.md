# Web Content Extractor

채용공고 URL을 ChatGPT에 건네면 본문과 포스터 속 글자를 읽어 오는 MCP 서버입니다. 지원할 공고를 Notion에 모을 때마다 모집 요건과 마감일을 옮겨 적었고, 이미지 공고는 텍스트를 복사하기도 어려웠습니다. 이 작업을 줄이려고 AI를 활용해 서버를 개발하고, 실제 공고와 추출 결과를 직접 대조했습니다.

## 공고 한 건이 기록되는 과정

**ChatGPT → MCP 서버 → ChatGPT → Notion**

1. ChatGPT가 공고 URL로 `extract_webpage(url)`을 호출합니다.
2. 서버가 HTML 본문, 페이지에 포함된 프레임(`srcdoc`), 이미지 OCR 결과를 원문 순서대로 합칩니다. 중복된 줄을 걸러내고 텍스트 출처와 이미지별 처리 결과를 함께 반환합니다.
3. ChatGPT가 결과에서 모집 요건과 마감일 등을 정리하고, 연결된 Notion 도구로 데이터베이스에 기록합니다.

## 검증과 성과

6개 채용 사이트의 공고 10건에서 추출 결과를 원문과 비교하고 누락 항목과 오류를 확인했습니다. 대표 공고 3건에서는 공고 한 건을 정리하는 데 걸린 시간이 수동 평균 **77초**에서 MCP 활용 시 **53초**로 줄었습니다. 건당 약 24초, 약 30% 단축한 결과입니다.

## 실행

Python · Beautiful Soup · MCP SDK 2.3.0(Streamable HTTP)을 사용합니다. OCR은 macOS에서 Apple Vision, Linux에서 Tesseract가 담당합니다. Render 배포본은 Docker로 실행합니다.

저장소 루트에서 Docker로 빌드하고 테스트한 뒤 서버를 시작합니다.

```bash
docker build -t web-content-mcp .
docker run --rm --network none web-content-mcp python -m unittest -q
docker run --rm -p 127.0.0.1:18000:8000 web-content-mcp
```

로컬 MCP 클라이언트에서 `http://127.0.0.1:18000/mcp`에 연결합니다. 기본 로컬 실행은 인증 없이 동작합니다.

| 도구 | 동작 |
|---|---|
| `test_connection(url)` | 전달한 URL을 응답에 그대로 돌려줘 MCP 호출이 도달했는지 확인합니다. |
| `extract_webpage(url)` | 제목, 본문, 출처, 이미지별 상태를 JSON 문자열로 반환합니다. 이 폴더의 서버는 한 번의 호출에서 추출 결과 또는 시간 초과 오류를 반환합니다. |

## 배포 상태와 한계

- [12월 23일 Render 배포 코드](https://github.com/joooii/web-content-mcp/tree/fa3f59e)는 긴 OCR 작업을 이어받을 수 있습니다. Linux에서 25초 안에 작업이 끝나지 않으면 `processing`을 반환하고 같은 URL로 다시 호출해 결과를 받습니다.
- Render에서는 Auth0 액세스 토큰의 서명, 발급자, 대상, 만료, 앱과 사용자, `web:extract` 권한을 확인합니다. 2026년 12월 23일 배포는 성공했으나, 12월 25일 ChatGPT의 연결 테스트에서는 재인증이 필요하다는 오류가 반환돼 원격 추출을 확인할 수 없었습니다.
- 서버는 최초 HTML과 인라인 프레임을 읽습니다. JavaScript 실행이나 외부 프레임 로딩이 필요한 내용은 빠질 수 있습니다. 잡코리아 공고 검증에서는 본문 일부를 읽었지만 대표 이미지가 HTTP 403을 반환해 해당 이미지의 모집 요건은 확인할 수 없었습니다.
- 긴 포스터는 처리 시간이 길고 한영 혼합 용어는 오인식될 수 있습니다. 지원 자격과 마감일처럼 중요한 항목은 원문과 대조해야 합니다.

[상세 기술 명세와 macOS 실행법](docs/technical-spec.md) · [Render 및 Auth0 설정](RENDER.md)
