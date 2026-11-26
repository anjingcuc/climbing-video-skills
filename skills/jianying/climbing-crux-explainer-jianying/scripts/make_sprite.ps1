# 生成可绑骨小人素材：libtv 文生图（Lib Image 2.5 Pro, 3:4）
$ErrorActionPreference = 'Stop'
$OutDir = 'D:\workspace\climbing-videos\crux-1120\sprite'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
Push-Location $OutDir
try {
  $proj = libtv project create '小人素材-绑骨' | ConvertFrom-Json
  $uuid = $proj.projectMeta.uuid
  libtv project use $uuid | Out-Null

  $prompt = @'
扁平插画风格的2D纸片人偶素材，正面T姿势：双臂水平伸直与肩同高，双腿竖直站立、两脚分开与肩同宽。圆形头部，圆角矩形躯干，四肢为圆头胶囊形；身体为单一暖灰色；在肩、肘、腕、髋、膝、踝十二个关节位置各画一个小的深蓝色实心圆点标记，直径约等于手腕粗细；腋下与躯干之间有清晰缝隙，两腿之间有缝隙；脖子细短；无阴影、无渐变、无多余装饰、无背景元素、纯白背景；左右严格对称；整体简洁清晰，像骨骼绑定动画使用的分件人偶。竖版3:4。
'@
  libtv node --x 60 --y 60 create '小人' -t image `
    --prompt $prompt `
    -s 'model=Lib Image 2.5 Pro' `
    -s modeType=text2image `
    -s ratio=3:4 `
    -s quality=max `
    -s resolution=4K *> create.log
  $terminal = libtv node '小人' --run 2> run.log | ConvertFrom-Json
  $urls = @($terminal.data.url | Select-Object -Unique)
  if ($terminal.status -ne 2 -or $urls.Count -eq 0) {
    $terminal | ConvertTo-Json -Depth 8 | Out-File -Encoding utf8 failed.json
    throw "生成失败 status=$($terminal.status)"
  }
  $n = 0
  foreach ($u in $urls) {
    $n++
    $ext = [System.IO.Path]::GetExtension(($u -split '\?')[0])
    Invoke-WebRequest -Uri $u -OutFile (Join-Path $OutDir "sprite-$n$ext") -TimeoutSec 300
  }
  Write-Host "saved $n sprite(s) to $OutDir"
  Write-Host "canvas: https://www.liblib.tv/canvas?projectId=$uuid"
} finally { Pop-Location }
