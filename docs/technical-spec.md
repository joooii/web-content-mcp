# 웹페이지 본문 추출기 기술 명세

## 이 폴더와 Render 배포판의 차이

| 항목 | 이 폴더의 Docker 실행 | 12월 23일 Render 배포판 |
|---|---|---|
| Linux OCR 한도 | 이미지당 50초, 전체 작업 예산 60초, 프로세스 강제 종료 66초 | 이미지당 200초, 전체 작업 예산 240초, 프로세스 강제 종료 246초 |
| 오래 걸리는 요청 | 한 번의 호출에서 결과 또는 오류 반환 | 25초 후에도 실행 중이면 `processing` 반환. 같은 URL로 재호출해 결과 수령 |
| 이미지 OCR 재사용 | 호출마다 인식 | 동일한 이미지 바이트의 인식 결과를 임시 캐시에 최대 32개 보관 |

로컬 기본 실행은 인증 없이 동작한다. 아래 원문의 인증 설명은 배포 전 기록이다. 현재 두 버전 모두 `RENDER` 또는 `MCP_REQUIRE_AUTH` 환경 변수가 비어 있지 않으면 Auth0 토큰 검증을 활성화한다. 원문의 동시 작업 2개와 24초 예산은 macOS 기준이며, 무료 요금 조건과 단일 이미지 성능 수치는 작성 당시 기록이다.

[Render 배포 커밋](https://github.com/joooii/web-content-mcp/tree/fa3f59e) · [인증 설정](../RENDER.md)

## 이 프로젝트의 기존 README 원문

# Web Content Extractor

기존 Python 3.10 가상환경에서 실행한다. MCP SDK 2.3.0의 streamable HTTP 서버와 두 도구 이름을 유지한다. 기존 터널 설정을 그대로 사용한다.

    venv/bin/python -m pip install -r requirements.txt
    clang -fobjc-arc -framework Foundation -framework Vision -framework ImageIO -framework CoreGraphics vision_ocr.m -o vision_ocr
    venv/bin/python -m unittest -v
    venv/bin/python server.py

Apple Silicon Mac, Xcode Command Line Tools, 한국어·영어 정확 모드를 지원하는 macOS Vision이 필요하다. EasyOCR은 PyTorch와 모델 가중치를 사용한다. 기존 Python 3.10 환경에 이 의존성을 추가하는 대신 로컬 Vision 실행 파일을 사용한다. 다른 Mac으로 옮길 때 위 명령으로 다시 빌드한다. OCR 실행이 제한된 환경에서는 이미지별 실패 사유를 확인한다.

## 응답

extract_webpage(url)은 JSON 문자열을 반환한다. 기존 success, url, title, content 필드를 유지한다. sources의 kind는 html, iframe_srcdoc, ocr 중 하나이며 start(포함), end(제외)는 Python 문자열 content 기준 문자 인덱스다. images에는 최종 이미지 주소(쿼리 제외), 발견 위치(origin), 상태(ok, no_text, skipped)가 있다. skipped에는 reason도 있다. HTML을 읽었으면 이미지 실패에도 success는 true다. 본문은 HTML, 인라인 프레임, OCR을 원문에 등장한 위치에서 합치며 최대 30,000자다.

main, article, body 순으로 본문을 선택한다. srcdoc 프레임 최대 3개를 한 단계까지 읽고, 외부 프레임이나 자바스크립트를 실행하지 않는다. 본문 img의 lazy 속성, srcset 첫 후보, src에서 중복을 제거한다. 이미지 응답은 MIME 표기와 독립적으로 바이트 서명과 ImageIO 디코더에서 확인한다. 요청 경로와 쿼리는 기존 퍼센트 인코딩을 보존한다. OCR 줄은 공백과 대소문자를 정규화해 HTML과 일치하거나 이전 OCR에서 나온 줄을 생략한다. OCR은 단일 프레임 JPEG, PNG, WebP를 지원한다.

## 요청 한도

페이지 2 MB, 이미지당 4 MB, 이미지 최대 4개, 가로·세로 각각 최대 16,000픽셀, 일반 이미지 1,200만 픽셀, 높이가 너비의 두 배 이상인 포스터는 2,000만 픽셀이다. 긴 이미지는 높이 2,000픽셀 단위로 100픽셀씩 겹쳐 읽는다. 이미지 크기는 디코딩 전 메타데이터로 검사한다. HTTP(S) 80/443만 허용한다. 각 요청과 리디렉션(최대 3회)에서 DNS 결과를 검사하고 공개 IPv4 주소로 소켓을 직접 연결한다. HTTPS는 원래 호스트로 인증서를 검증한다. 프록시와 쿠키를 사용하지 않는다. 비압축 응답을 요청하되 gzip·deflate 응답은 압축 전후 크기를 제한해 읽는다. HTTP 403 등은 그대로 처리한다. 추출 작업은 동시 2개이고 내부 예산 24초, 이미지 OCR당 18초, 작업 프로세스 그룹의 강제 종료 한도는 30초다. 전체 시간 초과 시 오류 JSON을 반환한다.

잡코리아 공고 50426771은 최초 HTML의 srcdoc에 회사 소개·지원 서류·근무 조건이 있다. 대표 이미지 요청은 검증 시 HTTP 403이었다. 이 이미지의 내용이나 별도 포지션 화면의 상세 요건까지 추출했다고 간주하지 않는다.


## Docker 및 무료 배포 검토

서버 시작 명령은 하나이며 MCP 요청마다 제한된 수명의 Python 작업 프로세스를 실행한다. 별도 Python HTTP 서버는 필요하지 않다. macOS에서는 Vision, Linux 컨테이너에서는 Tesseract kor+Hangul+eng를 사용한다. Docker 버전은 이미지 형식·픽셀 수를 먼저 검사하고 한 번에 한 요청을 처리한다. OCR 시간 제한은 이미지당 50초, 전체 작업 예산은 60초, 작업 프로세스의 강제 종료 한도는 66초다.

프로젝트 폴더에서 다음 명령으로 빌드·테스트·실행한다.

    docker build -t web-content-mcp:local-tesseract .
    docker run --rm --network none web-content-mcp:local-tesseract python -m unittest -q
    docker run --rm --cpus=1 --memory=512m --memory-swap=512m -p 127.0.0.1:18000:8000 web-content-mcp:local-tesseract

로컬 MCP 주소는 http://127.0.0.1:18000/mcp 이다. 모델은 빌드할 때 내려받고 이미지 안에 보관한다. 실행 중에는 공고 페이지와 게시된 이미지를 읽을 때만 외부 연결이 필요하다. 맥북 종료 후 사용하려면 별도로 켜져 있는 호스트에서 컨테이너를 실행해야 한다.

로컬 크몽 이미지 2,000 × 9,260 픽셀 한 장을 Vision으로 처리한 결과는 3.27초, 최대 RSS 약 223 MiB였다. Python 서버 및 다른 요청을 제외한 값이다. 소형 인스턴스에서 Linux OCR 동시 실행은 1개로 시작하고 서버 포함 최대 메모리와 절전 후 첫 MCP 호출의 성공 여부를 측정한다.

현재 서버에는 호출자 인증이 없다. 공개 배포 전 MCP 진입점에 OAuth 토큰 검증(발급자·대상·만료·권한 확인)을 적용하고, 인증 전 요청은 추출기에 전달하지 않는다. 기존 공개 IPv4 연결 제한과 리디렉션별 검사를 유지하고 클라우드 내부망 및 메타데이터 접근을 네트워크에서도 차단한다.

Render Free는 워크스페이스당 월 750 인스턴스 시간이며 미사용 15분 뒤 절전, 재시작에 약 1분이 걸린다. 월 0원 목표라면 결제 수단 없는 무료 워크스페이스에서 한도 초과 시 중단되는 조건을 확인한다. 대역폭과 빌드 시간도 한도가 있다. https://render.com/docs/free
