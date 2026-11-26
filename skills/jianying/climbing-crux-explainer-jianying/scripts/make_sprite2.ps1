# 生成绑骨小人素材 v2：正面 + 背面两张（libtv 文生图）
param([Parameter(Mandatory=$true)][string]$OutDir)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
Push-Location $OutDir
try {
  $proj = libtv project create '小人素材v2-3D绑骨' | ConvertFrom-Json
  $uuid = $proj.projectMeta.uuid
  libtv project use $uuid | Out-Null

  $front = @'
3D软卡通风格的单个小人素材，正面视图T姿势站立（面朝镜头）：双臂水平伸直与肩同高，双腿竖直、两脚向外分开45度站立。身体有柔和的三维体积感和渐变阴影（圆柱形四肢、球状关节），非平面色块。皮肤为浅暖灰色；膝盖和手肘的正面为浅色（膝盖正面有浅色膝盖骨高光）；脚尖圆润前伸、脚后跟平直后收，侧面轮廓能明显区分脚尖与脚跟；手为简单的圆手套。左右肩、肘、腕、髋、膝、踝十二个关节处各画一个深蓝色小实心圆点标记，直径约等于手腕粗细。腋下与躯干之间有缝隙，两腿之间有缝隙。脖子短粗。纯白背景，无地面阴影、无道具、无表情细节，左右对称，简洁清晰，像3D骨骼绑定动画用的分件人偶。竖版3:4。
'@
  $back = @'
3D软卡通风格的单个小人素材，背面视图T姿势站立（背对镜头，看到后脑勺和背）：双臂水平伸直与肩同高，双腿竖直、两脚向外分开45度。身体有柔和的三维体积感和渐变阴影（圆柱形四肢、球状关节）。四肢背面为明显更深一档的冷蓝灰色（与浅暖灰正面形成对比，便于区分朝向）；膝盖和手肘背面为深色且无高光；脚后跟圆润突出朝向镜头后方，脚尖远端收窄。左右肩、肘、腕、髋、膝、踝十二个关节处各画一个深蓝色小实心圆点标记，直径约等于手腕粗细。腋下与躯干之间有缝隙，两腿之间有缝隙。脖子短粗。纯白背景，无地面阴影、无道具，左右对称，简洁清晰，与正面视图同一角色的背面。竖版3:4。
'@
  libtv node --x 60 --y 60 create '正面' -t image --prompt $front `
    -s 'model=Lib Image 2.5 Pro' -s modeType=text2image `
    -s ratio=3:4 -s quality=max -s resolution=4K *> front.log
  $t1 = libtv node '正面' --run 2> front_run.log | ConvertFrom-Json
  libtv node --x 900 --y 60 create '背面' -t image --prompt $back `
    -s 'model=Lib Image 2.5 Pro' -s modeType=text2image `
    -s ratio=3:4 -s quality=max -s resolution=4K *> back.log
  $t2 = libtv node '背面' --run 2> back_run.log | ConvertFrom-Json
  foreach ($p in @(@('正面', $t1), @('背面', $t2))) {
    $name, $t = $p
    $urls = @($t.data.url | Select-Object -Unique)
    if ($t.status -ne 2 -or $urls.Count -eq 0) {
      $t | ConvertTo-Json -Depth 8 | Out-File -Encoding utf8 "failed_$name.json"
      throw "$name 生成失败 status=$($t.status)"
    }
    $u = $urls[0]
    $ext = [System.IO.Path]::GetExtension(($u -split '\?')[0])
    Invoke-WebRequest -Uri $u -OutFile (Join-Path $OutDir "sprite_$name$ext") -TimeoutSec 300
    Write-Host "saved sprite_$name$ext"
  }
  Write-Host "canvas: https://www.liblib.tv/canvas?projectId=$uuid"
} finally { Pop-Location }
