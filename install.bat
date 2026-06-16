@echo off
chcp 65001 >nul
echo ========================================
echo   SMS Forwarder - 手机验证码转发工具
echo   安装依赖中...
echo ========================================
echo.
python -m pip install -r "%~dp0requirements.txt"
echo.
echo 依赖安装完成！
echo.
echo 下一步: 运行 python setup.py 进行首次配置
echo 启动:  运行 python sms_forward.py
echo.
pause
