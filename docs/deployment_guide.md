# TiDB Cloud 연결 및 Streamlit Community Cloud 배포 가이드

## 1. TiDB Cloud 데이터베이스 준비
1. [TiDB Cloud](https://tidbcloud.com/) 로그인 후 **Serverless** 클러스터 생성 (Region: Tokyo `ap-northeast-1` 또는 Seoul 권장).
2. 클러스터 생성 완료 후 **Connect** 버튼을 클릭하고 연결 정보를 확인합니다.
   - `Host`: `gateway01.<region>.prod.aws.tidbcloud.com`
   - `Port`: `4000`
   - `User`: `<prefix>.root`
   - `Password`: 생성한 비밀번호 (분실 시 Reset Password)
3. TiDB Cloud SQL Editor 또는 로컬 MySQL 클라이언트에서 데이터베이스를 생성합니다.
   ```sql
   CREATE DATABASE IF NOT EXISTS tk2_thermallab CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   ```
4. 테이블은 `database/schema.sql`을 SQL Editor에서 직접 실행하거나, 웹 앱 사이드바의 **테이블 스키마 생성** 버튼으로 자동 생성할 수 있습니다.
5. 샘플 데이터는 웹 앱 사이드바의 **Synthetic Demo 데이터 적재** 버튼(또는 `database/seed.sql`)으로 적재합니다.

---

## 2. GitHub 저장소 업로드 체크리스트
업로드 전 아래 항목을 반드시 확인하세요.

- [ ] `.streamlit/secrets.toml` 파일이 GitHub 커밋 대상에서 제외되었는가? (`.gitignore` 확인)
- [ ] 비밀번호, API Key, 개인 연구 미공개 데이터가 포함되지 않았는가?
- [ ] `.venv`, `__pycache__`, `.pytest_cache`가 제외되었는가?
- [ ] `TK2_ThermalLab_Web` 폴더 내 `app.py`, `requirements.txt`, `core/`, `legacy/`, `database/`, `services/`, `pages/`, `docs/`, `sample_data/`가 모두 포함되었는가?

---

## 3. Streamlit Community Cloud 배포 절차
1. [share.streamlit.io](https://share.streamlit.io/)에 GitHub 계정으로 로그인합니다.
2. **New app**을 클릭하고 아래 항목을 입력합니다.
   - **Repository**: 업로드한 GitHub 저장소
   - **Branch**: `main`
   - **Main file path**: `TK2_ThermalLab_Web/app.py` (저장소 루트에 `TK2_ThermalLab_Web`가 있는 경우; 루트에 바로 올렸다면 `app.py`)
   - **Python version**: `3.11` 또는 `3.12` 권장 (Advanced settings에서 선택)
3. **Advanced settings → Secrets** 입력란에 아래와 같이 TiDB Cloud 접속 정보를 등록합니다.
   ```toml
   [database]
   DB_HOST = "gateway01.<region>.prod.aws.tidbcloud.com"
   DB_PORT = 4000
   DB_USER = "<prefix>.root"
   DB_PASSWORD = "<your_password>"
   DB_NAME = "tk2_thermallab"
   DB_SSL_VERIFY = true
   ```
4. **Deploy!** 클릭 후 빌드가 완료되면 공개 URL(예: `https://<app-name>.streamlit.app`)이 발급됩니다.
5. 배포된 웹사이트에서 사이드바의 **DB 연결 테스트 → 테이블 스키마 생성 → Synthetic Demo 데이터 적재** 순서로 클릭해 초기 데이터를 반영합니다.

---

## 4. 공개 URL QR코드 생성 방법
1. 배포 완료 후 발급된 공개 URL을 복사합니다.
2. 앱 내 **About → 6. 접속 URL QR코드 생성기** 입력란에 공개 URL을 붙여넣으면 즉시 QR코드 이미지 미리보기 및 `tk2_thermallab_qr.png` 다운로드가 가능합니다.
3. 또는 Python CLI로 생성할 수도 있습니다.
   ```bash
   python -c "import qrcode; qrcode.make('https://YOUR-APP-URL.streamlit.app').save('tk2_thermallab_qr.png')"
   ```
