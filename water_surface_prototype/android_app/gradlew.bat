@echo off
setlocal
if not exist "%~dp0gradle\wrapper\gradle-wrapper.jar" goto use_gradle
set "JAVA_EXE=java.exe"
if defined JAVA_HOME set "JAVA_EXE=%JAVA_HOME%\bin\java.exe"
"%JAVA_EXE%" -classpath "%~dp0gradle\wrapper\gradle-wrapper.jar" org.gradle.wrapper.GradleWrapperMain %*
exit /b %ERRORLEVEL%
:use_gradle
call gradle %*
exit /b %ERRORLEVEL%
