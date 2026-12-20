# 개인용 ChatGPT MCP 배포

## 비용 조건

Render의 월 요금이 0인 개인 워크스페이스에서 결제 수단이 없고 유료 리소스나 계약이 없는지 Billing 화면으로 확인한다. Auth0도 결제 수단 없는 Free 테넌트와 기본 도메인을 사용한다. 카드 입력이나 유료 플랜이 요구되면 중단한다. Blueprint에는 무료 Docker 웹 서비스 하나만 있다. 데이터베이스, 디스크, 예약 작업, 깨우기용 모니터는 필요 없다. 자동 배포는 꺼져 있다. Render는 카드 없는 계정에서 무료 대역폭을 모두 쓰면 서비스를 중지하고, 빌드 시간을 모두 쓰면 새 빌드를 중지한다. 절전 후 첫 호출은 약 1분이 걸릴 수 있다.

## 배포 승인 후 연결

1. 프로젝트 코드를 비공개 Git 저장소에 올린 뒤 Render Blueprint에서 연결한다. 가상환경, 생성된 Vision 실행 파일, 비밀값은 업로드할 필요가 없다. Render가 표시하는 서비스 URL을 확인한다. 최종 호스트명이 확정되면 아래 API Identifier를 그 이름에 맞춘다.
2. Auth0 Free에 개인용 Regular Web Application을 등록한다. Authorization Code와 PKCE S256을 사용하고 연결할 본인 사용자를 준비한다. Auth0 Users 화면의 User ID가 허용할 subject다. Tenant Settings > Advanced에서 Resource Parameter Compatibility Profile을 켠다.
3. Auth0 Custom API의 Identifier를 Render HTTPS 주소에 /mcp를 붙인 값으로 지정한다. 예시는 https://YOUR-SERVICE.onrender.com/mcp 이다. 서명 방식 RS256, API permission web:extract를 설정하고 해당 앱·사용자가 이 권한을 요청할 수 있게 한다. 이메일 대신 User ID가 일치해야 도구를 사용할 수 있다.
4. Render Blueprint의 비공개 입력값 AUTH0_ISSUER(테넌트의 HTTPS 주소), AUTH0_CLIENT_ID(해당 앱 ID), AUTH0_OWNER_SUB(본인 User ID)를 설정한다. Render는 PORT와 RENDER_EXTERNAL_URL을 제공한다. 서버는 공개키로 검증하므로 클라이언트 시크릿을 Render에 넣을 필요가 없다.
5. 사용자 승인 및 청구 조건 재확인 후 무료 서비스 하나를 배포한다. 서버가 올린 /.well-known/oauth-protected-resource/mcp 문서에서 resource와 authorization_servers가 맞는지, 미인증 /mcp 요청이 401인지 확인한다.
6. ChatGPT에서 개인용 MCP 연결을 추가하거나 기존 연결을 수정한다. 서버 주소는 Render HTTPS 주소의 /mcp, 인증 방식은 OAuth이다. 사전 등록한 앱의 Client ID와 Client Secret은 ChatGPT 연결 설정에 입력한다. ChatGPT가 해당 연결에 표시하는 정확한 리디렉션 URI를 Auth0 Allowed Callback URLs에 등록한다. 와일드카드는 사용하지 않는다. 본인으로 로그인해 권한을 승인한다.
7. 로컬 추출 서버를 끄고 ChatGPT에서 example.com과 크몽 공고를 호출한다. 미사용 15분 이후 첫 연결과 OCR도 확인한다. 무료 인스턴스가 절전 중이면 첫 요청에서 제한 시간을 넘길 수 있으므로 기동 후 재시도한다. 한도 초과로 중지됐을 때는 무료 한도가 갱신될 때까지 기다린다.

공식 안내

- [Render 무료 사용 및 초과 처리](https://render.com/docs/free)
- [Auth0 요금](https://auth0.com/pricing)
- [Auth0 resource 매개변수 설정](https://support.auth0.com/center/s/article/mcp-audience-error-with-auth0)
- [ChatGPT OAuth 연결](https://developers.openai.com/plugins/build/auth)
