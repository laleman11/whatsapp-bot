from __future__ import annotations

from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/calendar"]
CLIENT_SECRET_FILE = Path("client_secret.json")
TOKEN_FILE = Path("token.json")


def main() -> None:
    flow = InstalledAppFlow.from_client_secrets_file(
        str(CLIENT_SECRET_FILE),
        scopes=SCOPES,
    )
    creds = flow.run_local_server(
        host="localhost",
        port=8765,           # puedes usar otro puerto alto libre (ej. 8080, 8888…)
        prompt="consent",
        authorization_prompt_message="Abre la URL en el navegador y autoriza el acceso.",
    )
    TOKEN_FILE.write_text(creds.to_json())
    print(f"Token guardado en {TOKEN_FILE.resolve()}")


if __name__ == "__main__":
    main()
