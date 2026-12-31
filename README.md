# mom-site
엄마 쇼핑몰 사이트

## 운영 실행

1. Python 3.8 이상과 의존성을 설치합니다.
   ```bash
   python -m pip install -r requirements.txt
   ```
2. `.env.example`을 `.env`로 복사하고 운영 값을 설정합니다.
   - `FLASK_SECRET_KEY`: 충분히 긴 무작위 문자열
   - `ADMIN_PASSWORD_HASH`: 아래 명령으로 생성한 관리자 비밀번호 해시
   - HTTPS 운영 시 `COOKIE_SECURE=true`, `FORCE_HTTPS=true`
   - 프록시 뒤에서 실행 시 `TRUST_PROXY_HEADERS=true`
3. 비밀번호 해시 생성:
   ```bash
   python -c "from werkzeug.security import generate_password_hash; print(generate_password_hash(input('Password: '), method='scrypt'))"
   ```
4. 개발 확인:
   ```bash
   python app.py
   ```
5. Windows 운영 서버:
   ```bash
   waitress-serve --host=0.0.0.0 --port=5000 app:app
   ```
6. Linux 운영 서버:
   ```bash
   gunicorn --bind 0.0.0.0:5000 --workers 2 --timeout 120 app:app
   ```
