$secure = Read-Host "Пароль администратора" -AsSecureString
$ptr = [IntPtr]::Zero

try {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)

    $body = @{
        login = "admin"
        password = $password
    } | ConvertTo-Json -Compress

    $auth = Invoke-RestMethod `
        -Uri "http://127.0.0.1:8000/auth/login" `
        -Method POST `
        -ContentType "application/json" `
        -Body $body

    if (-not $auth.success -or -not $auth.token) {
        throw "Сервер не вернул успешную авторизацию и токен."
    }

    Write-Host "`nADMIN LOGIN: SUCCESS" -ForegroundColor Green

    $headers = @{
        Authorization = "Bearer $($auth.token)"
    }

    $status = Invoke-RestMethod `
        -Uri "http://127.0.0.1:8000/ai/qwen/status" `
        -Headers $headers `
        -Method GET

    Write-Host "`n=== QWEN STATUS ===" -ForegroundColor Cyan
    $status | ConvertTo-Json -Depth 10

}
catch {
    Write-Host "`nERROR: $($_.Exception.Message)" -ForegroundColor Red

    if ($_.Exception.Response) {
        Write-Host "HTTP STATUS: $([int]$_.Exception.Response.StatusCode)"
    }
}
finally {
    $password = $null
    $body = $null
    $auth = $null
    $headers = $null
    $status = $null

    if ($ptr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }

    if ($secure) {
        $secure.Dispose()
    }
}
