# frontend

검사 셀 화면입니다. **프레임워크와 빌드 도구를 쓰지 않습니다.**

```
public/index.html   화면
public/style.css    라이트/다크 모두 대응
public/app.js       WebSocket 수신 + Canvas 곡선
```

FastAPI 가 `public/` 을 그대로 서빙합니다. 빌드 단계가 없어 저장하고 새로고침하면 끝입니다.

**외부 라이브러리를 쓰지 않은 이유** — 실습실이 오프라인일 수 있어 CDN 을 믿을 수
없고, `node_modules` 는 레포에 넣지 않기로 되어 있습니다. 곡선 하나 그리는 데는
Canvas 로 충분합니다.

```bash
./scripts/run_web.sh    # 프로젝트 루트에서. http://localhost:8000
```

`node_modules/`, `dist/`는 `.gitignore`에 있습니다. **절대 커밋하지 마세요.**
`node_modules`는 수백 MB에 파일 수만 개라 한 번 들어가면 레포가 망가집니다.

```bash
cd frontend
npm install
npm run dev
```
