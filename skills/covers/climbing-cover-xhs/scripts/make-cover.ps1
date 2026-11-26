# 生成小红书攀岩封面：上传原图 -> libtv 图生图（Lib Image 2.5 Pro, max/4K, 3:4）-> 下载校验。
# 阻塞运行（4K 极致画质约 1-2 分钟），直接等进程退出读 stdout JSON，勿另加轮询。
param(
  [Parameter(Mandatory = $true)][string]$Image,   # 原图路径（建议绝对路径）
  [Parameter(Mandatory = $true)][string]$Prompt,  # 按 references/prompt-template.md 组装好的完整提示词
  [string]$Name = '封面',                          # 画布名后缀，建议用主文案
  [string]$OutDir = '.\xhs-cover-output'           # 输出目录（同时承载 .libtv 画布绑定）
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$Image = (Resolve-Path $Image).Path
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path
Push-Location $OutDir
try {
  # 1) 新建独立画布（每次封面一张画布，网页端可追溯）
  $proj = libtv project create "封面-$Name" | ConvertFrom-Json
  $uuid = $proj.projectMeta.uuid
  libtv project use $uuid | Out-Null

  # 2) 上传原图为资源节点
  libtv upload "原图" -t image -f $Image --x 60 --y 60 *> upload.log

  # 3) 建生成节点并触发生成（--run 阻塞至终态，stdout 为终态 JSON）
  libtv node --x 520 --y 60 create "封面" -t image `
    --prompt $Prompt `
    -s 'model=Lib Image 2.5 Pro' `
    -s modeType=image2image `
    -s ratio=3:4 `
    -s quality=max `
    -s resolution=4K `
    --left 原图 *> create.log
  $terminal = libtv node "封面" --run 2> run.log | ConvertFrom-Json

  $urls = @($terminal.data.url | Select-Object -Unique)
  if ($terminal.status -ne 2 -or $urls.Count -eq 0) {
    $terminal | ConvertTo-Json -Depth 8 | Out-File -Encoding utf8 failed.json
    throw "生成失败：status=$($terminal.status)，终态 JSON 已存 failed.json，stderr 见 run.log"
  }

  # 4) 下载并校验 3:4
  $files = @()
  $n = 0
  foreach ($u in $urls) {
    $n++
    $ext = [System.IO.Path]::GetExtension(($u -split '\?')[0])
    $out = Join-Path $OutDir "cover-$n$ext"
    foreach ($try in 1..3) {
      try { Invoke-WebRequest -Uri $u -OutFile $out -TimeoutSec 300 -ErrorAction Stop; break }
      catch { Start-Sleep -Seconds (3 * $try) }
    }
    $img = [System.Drawing.Image]::FromFile($out)
    $w = $img.Width; $h = $img.Height
    $ratio = [math]::Round($w / $h, 4)
    $img.Dispose()
    if ([math]::Abs($ratio - 0.75) -gt 0.03) { Write-Warning "cover-$n 比例 $ratio 偏离 3:4" }
    $files += @{ file = $out; width = $w; height = $h; ratio = $ratio }
  }

  [pscustomobject]@{
    ok        = $true
    canvas    = "https://www.liblib.tv/canvas?projectId=$uuid"
    uuid      = $uuid
    outDir    = $OutDir
    covers    = $files
    canvasDir = $OutDir   # 迭代重跑时在此目录执行 libtv node "封面" ...
  } | ConvertTo-Json -Depth 5
}
finally { Pop-Location }
