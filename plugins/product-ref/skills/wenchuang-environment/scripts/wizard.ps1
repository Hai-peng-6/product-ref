$ErrorActionPreference='Stop'
$main=Join-Path $PSScriptRoot 'environment.ps1'
$hostExe=(Get-Process -Id $PID).Path
& $hostExe -NoProfile -File $main -Mode Check
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
$choice=Read-Host '直接回车退出。输入 1 仅下载缺项，输入 2 部署环境并配置 MCP，输入 3 为已有环境连接 MCP（商业软件只准备安装器）'
$adapter=Join-Path $PSScriptRoot '..\..\..\mcp\register.ps1'
function Enable-StudioMcp([string]$location,[string]$softwareLocation){
    $options=@()
    if($location){$options+=@('-Root',$location)}
    if($softwareLocation){$options+=@('-SoftwareRoot',$softwareLocation)}
    $agyPlugin=Join-Path $HOME '.gemini\config\plugins\product-ref\plugin.json'
    if((Test-Path -LiteralPath $agyPlugin) -and (Read-Host '检测到 Antigravity 已安装插件，输入 Y 自动写入插件 mcp_config.json，其他输入跳过') -eq 'Y'){$options+='-Antigravity'}
    if((Get-Command codex -ErrorAction SilentlyContinue) -and (Read-Host '输入 Y 将 MCP 注册到当前用户的 Codex，其他输入仅生成通用配置') -eq 'Y'){$options+='-Codex'}
    if((Read-Host '输入 Y 实测五款软件（会按需启动），其他输入仅检查接口') -eq 'Y'){$options+='-TestAll'}
    & $hostExe -NoProfile -File $adapter @options
    if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
}
if($choice -eq '3'){
    $location=Read-Host '输入已有运行环境路径，回车使用之前记住的目录'
    Enable-StudioMcp $location.Trim().Trim('"') ''
    return
}
if($choice -notin '1','2'){return}
$mode=if($choice -eq '1'){'Fetch'}else{'Apply'}
$p=Read-Host '配置范围：1 仅运行环境，2 加平面设计，3 加 Blender，4 全部。其他输入退出'
$profileName=@{'1'='Runtime';'2'='Design';'3'='Model';'4'='All'}[$p]
if(!$profileName){return}
$root=Read-Host '请输入独立环境和缓存的绝对路径，留空取消'
if([string]::IsNullOrWhiteSpace($root)){return}
$params=@('-Mode',$mode,'-Profile',$profileName,'-Root',$root.Trim().Trim('"'))
if($profileName -in 'All','Model'){
    $software=Read-Host 'Blender 便携版的父目录，留空使用前述目录'
    if($software){$params+=@('-SoftwareRoot',$software.Trim().Trim('"'))}
}
if($mode -eq 'Apply' -and (Read-Host '记住路径供下次检测？输入 Y 记住，其他输入不记录') -eq 'Y'){$params+='-Remember'}
& $hostExe -NoProfile -File $main @params
$code=$LASTEXITCODE
if($mode -eq 'Apply' -and $code -in 0,2){Enable-StudioMcp $root.Trim().Trim('"') ([string]$software).Trim().Trim('"')}
exit $code
