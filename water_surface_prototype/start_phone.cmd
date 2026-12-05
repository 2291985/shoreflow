@echo off
cd /d "%~dp0"
rem USB: adb reverse tcp:8765 tcp:8765 then open the localhost URL on the phone.
rem Wi-Fi HTTPS: pass --ssl-cert certificate.pem --ssl-key private-key.pem
rem Use a certificate trusted by the phone and valid for its LAN URL.
python server.py --host 0.0.0.0 %*
pause
