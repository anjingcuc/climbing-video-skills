# 出整版成图：上传 3:4 源图 -> libtv 图生图（Lib Image 2.6 Pro · max · 4K · 3:4）-> 读回节点 -> 下载校验。
#
# 这是计费调用（4K 极致画质约 1–2 分钟）：阻塞等进程退出再读 stdout，不要另加轮询或超时。
# 失败不自动重试——重试就是再付一次钱；先看 failed.json 与 run.log。
# 已有同源图、同提示词的整版成图时用 -Plate 复用，完全不调 libtv。
#
#   pwsh scripts/make-cover.ps1 -Image <3:4 源图> -PromptFile <完整提示词.txt> -OutDir <项目目录>/work/cover/canvas
#                                [-Name <画布名后缀>] [-Plate <已有整版成图>] [-Libtv <libtv 可执行文件>] [-Model <模型名>]
#
# stdout 是结果 JSON：ok / reused / uuid / canvas / prompt / plates[{file,width,height,ratio}]。
# 退出码：0 成功；2 输入错误（源图或要复用的整版成图读不到、不是 3:4）；3 生成或下载失败（failed.json + 各步 .log）。
param(
  [Parameter(Mandatory = $true)][string]$Image,   # 3:4 源图（scripts/crop.py 的产出）
  [string]$Prompt,                                # 完整提示词；与 PromptFile 二选一
  [string]$PromptFile,                            # cover_prompt.py 写出的 UTF-8 提示词文件
  [Parameter(Mandatory = $true)][string]$OutDir,  # 画布目录（承载 .libtv 绑定）：<项目目录>/work/cover/canvas
  [string]$Name = '封面',                           # 画布名后缀
  [string]$Plate,                                   # 已有整版成图：给了就复制过去，不调 libtv
  [string]$Libtv = 'libtv',                         # libtv 可执行文件；不在 PATH 上时给全路径
  [string]$Model = 'Lib Image 2.6 Pro'              # -s model 只认展示名，不认 modelKey
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Drawing

function Fail([string]$Message, [int]$Code) {
  [Console]::Error.WriteLine("make-cover.ps1: $Message")
  exit $Code
}
function Get-Size([string]$Path) {
  $image = [System.Drawing.Image]::FromFile($Path)
  try { return @{ width = $image.Width; height = $image.Height; ratio = [math]::Round($image.Width / $image.Height, 4) } }
  finally { $image.Dispose() }
}
function Save-Json($Object, [string]$Path) { $Object | ConvertTo-Json -Depth 8 | Out-File -LiteralPath $Path -Encoding utf8 }
function Read-Json([string]$Text) {
  try { return ($Text | ConvertFrom-Json) } catch { return $null }
}

if ([string]::IsNullOrWhiteSpace($Prompt) -eq [string]::IsNullOrWhiteSpace($PromptFile)) {
  Fail '必须且只能提供 -Prompt 或 -PromptFile 其中之一' 2
}
if ($PromptFile) {
  if (-not (Test-Path -LiteralPath $PromptFile -PathType Leaf)) { Fail "读不到提示词文件 $PromptFile" 2 }
  $Prompt = (Get-Content -LiteralPath $PromptFile -Raw -Encoding UTF8).TrimEnd()
}
if (-not (Test-Path -LiteralPath $Image -PathType Leaf)) { Fail "读不到源图 $Image" 2 }
$Image = (Resolve-Path -LiteralPath $Image).Path
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path

# ---------- 复用已有整版成图：不调 libtv ----------
if ($Plate) {
  if (-not (Test-Path -LiteralPath $Plate -PathType Leaf)) { Fail "读不到要复用的整版成图 $Plate" 2 }
  $Plate = (Resolve-Path -LiteralPath $Plate).Path
  $size = Get-Size $Plate
  if ([math]::Abs($size.ratio - 0.75) -gt 0.03) { Fail "要复用的整版成图是 $($size.width)×$($size.height)，不是 3:4；排版前先用 scripts/crop.py 裁正" 2 }
  $file = Join-Path $OutDir ('plate' + [System.IO.Path]::GetExtension($Plate))
  Copy-Item -LiteralPath $Plate -Destination $file -Force
  @{ ok = $true; reused = $true; outDir = $OutDir; image = $Image; prompt = $Prompt; warnings = @();
     plates = @(@{ file = $file; width = $size.width; height = $size.height; ratio = $size.ratio }) } | ConvertTo-Json -Depth 5
  exit 0
}

# ---------- 出图：建画布 / 上传 / 建节点 / run / 读回 / 下载 ----------
Push-Location -LiteralPath $OutDir
try {
  # 1) 新建画布并把它绑定到本目录（写 .libtv/project.json），后面的子命令不用再给 -p
  $uuid = $null
  $project = Read-Json ((& $Libtv project create "封面-$Name" 2> project.log) -join "`n")
  if ($project) { $uuid = $project.projectMeta.uuid; if (-not $uuid) { $uuid = $project.uuid } }
  if (-not $uuid) { Save-Json @{ stage = 'project create'; output = $project } 'failed.json'; Fail "建画布失败：project create 没返回 uuid，见 failed.json 与 project.log" 3 }
  $null = & $Libtv project use $uuid 2> use.log

  # 2) 上传源图为资源节点
  $null = & $Libtv upload "源图" -t image -f $Image --x 60 --y 60 2>&1 | Out-File upload.log -Encoding utf8

  # 3) 建图生图节点：modeType 必须显式给，否则参考图连线被校验拒绝。建成与否看输出里有没有 newNodeKey
  $created = & $Libtv node --x 520 --y 60 create "封面" -t image --prompt $Prompt `
    -s "model=$Model" -s modeType=image2image -s ratio=3:4 -s quality=max -s resolution=4K --left 源图 2>&1
  $created | Out-File create.log -Encoding utf8
  $nodeExists = (($created -join "`n") -match 'newNodeKey')

  # 4) 生成：--run 阻塞到终态。它的 stdout 在 JSON 之后可能还有别的文本，所以不靠它解析
  $runExit = $null
  if ($nodeExists) {
    $null = & $Libtv node "封面" --run > run.stdout.json 2> run.log
    $runExit = $LASTEXITCODE
  }

  # 5) 读回节点：生成的图在 data.url，终态在 data.taskInfo.status（顶层没有 status）。这是唯一的事实源
  $node = $null
  if ($nodeExists) { $node = Read-Json ((& $Libtv node "封面" 2> read.log) -join "`n") }
  $urls = @()
  $status = $null
  if ($node -and $node.data) {
    $status = $node.data.taskInfo.status
    $urls = @($node.data.url | Where-Object { $_ -is [string] -and $_ -match '^https?://' } | Select-Object -Unique)
  }
  if ($urls.Count -eq 0) {
    Save-Json @{ stage = 'generate'; uuid = $uuid; canvas = "https://www.liblib.tv/canvas?projectId=$uuid";
                 nodeCreated = $nodeExists; runExit = $runExit; node = $node } 'failed.json'
    Fail "生成封面失败（节点状态 $status）：终态见 failed.json，stderr 见 create.log / run.log / read.log。先别重跑——run.log 里若已出现 status=2，图其实出了，进画布目录执行 libtv node 封面 读 data.url 再手动下载" 3
  }

  # 6) 下载并校验 3:4
  $plates = @()
  $warnings = @()
  $n = 0
  foreach ($url in $urls) {
    $n++
    $ext = [System.IO.Path]::GetExtension(($url -split '\?')[0])
    if ($ext -notmatch '^\.(png|jpe?g|webp)$') { $ext = '.png' }
    $file = Join-Path $OutDir "plate-$n$ext"
    $downloaded = $false
    foreach ($attempt in 1..3) {
      try { Invoke-WebRequest -Uri $url -OutFile $file -TimeoutSec 300 -ErrorAction Stop; $downloaded = $true; break }
      catch { Start-Sleep -Seconds (3 * $attempt) }
    }
    if (-not $downloaded) {
      Save-Json @{ stage = 'download'; uuid = $uuid; canvas = "https://www.liblib.tv/canvas?projectId=$uuid"; urls = $urls } 'failed.json'
      Fail "下载失败（已重试 3 次）：整版成图其实已生成，别重跑；URL 见 failed.json，手动下载" 3
    }
    $size = Get-Size $file
    if ([math]::Abs($size.ratio - 0.75) -gt 0.03) { $warnings += "plate-$n 比例 $($size.ratio) 偏离 3:4" }
    $plates += @{ file = $file; width = $size.width; height = $size.height; ratio = $size.ratio }
  }

  @{ ok = $true; reused = $false; uuid = $uuid; canvas = "https://www.liblib.tv/canvas?projectId=$uuid"; outDir = $OutDir
     image = $Image; prompt = $Prompt; model = $Model; status = $status; plates = $plates; warnings = $warnings } | ConvertTo-Json -Depth 5
}
finally { Pop-Location }
