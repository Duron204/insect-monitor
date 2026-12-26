<script setup lang="ts">
/**
 * 登录页品牌插画：手绘风田间监测场景（纯 SVG，静态无动画）。
 * 画面包含：远山与农田垄沟、作物叶片、太阳能监测立杆与摄像头、
 * LoRa 信号弧、以及被识别框标出的害虫。
 */
import { t } from '@/i18n'
</script>

<template>
  <svg
    class="login-hero-art"
    viewBox="0 0 640 480"
    role="img"
    :aria-label="t('login.artAlt')"
    xmlns="http://www.w3.org/2000/svg"
  >
    <defs>
      <linearGradient id="lh-hill-far" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#c9efdc" />
        <stop offset="1" stop-color="#a3e0c1" />
      </linearGradient>
      <linearGradient id="lh-hill-near" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#9adcb9" />
        <stop offset="1" stop-color="#6fca9c" />
      </linearGradient>
      <linearGradient id="lh-field" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#93dfb8" />
        <stop offset="1" stop-color="#3fae80" />
      </linearGradient>
      <linearGradient id="lh-leaf" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#5fd39f" />
        <stop offset="1" stop-color="#14915f" />
      </linearGradient>
      <linearGradient id="lh-leaf-dark" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#3cb883" />
        <stop offset="1" stop-color="#0c7a50" />
      </linearGradient>
      <linearGradient id="lh-pole" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0" stop-color="#ffffff" />
        <stop offset="0.55" stop-color="#e9f6ef" />
        <stop offset="1" stop-color="#c3e2d2" />
      </linearGradient>
      <linearGradient id="lh-panel" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#67b5ef" />
        <stop offset="1" stop-color="#2e7cc2" />
      </linearGradient>
      <linearGradient id="lh-sun" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#ffe9b3" />
        <stop offset="1" stop-color="#ffc24a" />
      </linearGradient>
      <radialGradient id="lh-sun-glow" cx="0.5" cy="0.5" r="0.5">
        <stop offset="0" stop-color="#ffd985" stop-opacity="0.55" />
        <stop offset="1" stop-color="#ffd985" stop-opacity="0" />
      </radialGradient>
      <linearGradient id="lh-cone" x1="1" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#fff3c4" stop-opacity="0.6" />
        <stop offset="1" stop-color="#ffd98d" stop-opacity="0.1" />
      </linearGradient>
      <linearGradient id="lh-cloud" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#ffffff" />
        <stop offset="1" stop-color="#eef9f3" />
      </linearGradient>
      <linearGradient id="lh-sky" x1="0" y1="0" x2="0.4" y2="1">
        <stop offset="0" stop-color="#f6fdf9" />
        <stop offset="0.6" stop-color="#e6f8ee" />
        <stop offset="1" stop-color="#d6f2e3" />
      </linearGradient>
      <clipPath id="lh-frame">
        <rect x="0" y="0" width="640" height="480" rx="38" />
      </clipPath>
    </defs>

    <g clip-path="url(#lh-frame)">
    <!-- 插画底板：柔和圆角天空 -->
    <rect x="0" y="0" width="640" height="480" fill="url(#lh-sky)" />

    <!-- ===== 背景：太阳、云、飞鸟 ===== -->
    <ellipse cx="524" cy="92" rx="105" ry="98" fill="url(#lh-sun-glow)" />
    <circle cx="524" cy="88" r="42" fill="url(#lh-sun)" />
    <path
      d="M506 84c4-14 16-22 28-18"
      fill="none"
      stroke="#fff7df"
      stroke-width="5"
      stroke-linecap="round"
      opacity="0.85"
    />
    <g fill="none" stroke="#f0a020" stroke-width="3" stroke-linecap="round" opacity="0.55">
      <path d="M524 28v-10" />
      <path d="M572 44l7-7" />
      <path d="M588 88h10" />
      <path d="M476 44l-7-7" />
      <path d="M462 88h-10" />
    </g>

    <g fill="url(#lh-cloud)">
      <path
        d="M64 108c0-14 12-24 26-24 4-12 15-20 29-20 15 0 27 9 31 22 13 0 24 9 24 22H64z"
      />
      <path
        d="M344 74c0-10 9-18 20-18 3-9 12-15 22-15 11 0 21 7 24 17 10 0 18 7 18 16h-84z"
        opacity="0.9"
      />
    </g>
    <g fill="none" stroke="#57907a" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M270 78c5-5 9-5 14 0 4-5 9-5 13 0" />
      <path d="M304 100c4-4 7-4 11 0 3-4 7-4 10 0" />
    </g>

    <!-- ===== 远山与丘陵 ===== -->
    <path
      d="M0 244c76-42 150-30 224-18 86 14 144-30 226-24 76 6 130 24 190 18v98H0z"
      fill="url(#lh-hill-far)"
    />
    <g fill="#66c797" opacity="0.8">
      <circle cx="96" cy="228" r="14" />
      <circle cx="116" cy="234" r="10" />
      <circle cx="78" cy="236" r="9" />
      <circle cx="560" cy="218" r="13" />
      <circle cx="580" cy="226" r="9" />
    </g>
    <path
      d="M0 270c104-36 198-22 292-12 96 10 164-22 252-16 40 3 74 10 96 12v104H0z"
      fill="url(#lh-hill-near)"
    />
    <g fill="#4ab889" opacity="0.85">
      <circle cx="42" cy="262" r="11" />
      <circle cx="60" cy="254" r="8" />
      <circle cx="214" cy="254" r="9" />
    </g>

    <!-- ===== 农田主体 ===== -->
    <path
      d="M0 286c132-18 252-14 386-12 92 2 170-2 254-4v210H0z"
      fill="url(#lh-field)"
    />

    <!-- 田垄：向地平线汇聚的弧线 -->
    <g fill="none" stroke-linecap="round">
      <path d="M322 274C282 312 186 368 20 436" stroke="#2c9e73" stroke-width="22" opacity="0.38" />
      <path d="M338 274C314 322 268 402 208 480" stroke="#8ce2b9" stroke-width="28" opacity="0.55" />
      <path d="M350 274C354 330 372 408 404 480" stroke="#2c9e73" stroke-width="26" opacity="0.34" />
      <path d="M362 274C406 326 498 394 648 452" stroke="#8ce2b9" stroke-width="24" opacity="0.5" />
      <path d="M374 274C452 318 558 354 668 384" stroke="#2c9e73" stroke-width="18" opacity="0.32" />
      <path d="M320 278C276 318 176 376 4 446" stroke="#eafff5" stroke-width="3" stroke-dasharray="4 16" opacity="0.7" />
      <path d="M340 278C318 326 274 408 216 480" stroke="#eafff5" stroke-width="3" stroke-dasharray="4 16" opacity="0.75" />
      <path d="M352 278C358 334 378 414 412 480" stroke="#eafff5" stroke-width="3" stroke-dasharray="4 16" opacity="0.65" />
      <path d="M364 278C410 332 504 398 644 452" stroke="#eafff5" stroke-width="3" stroke-dasharray="4 16" opacity="0.7" />
    </g>

    <!-- 田间小苗点缀 -->
    <g fill="#1f8f64" opacity="0.75">
      <path d="M404 330c6-9 14-9 20 0-6 5-14 5-20 0z" />
      <path d="M448 362c7-10 16-10 23 0-7 6-16 6-23 0z" />
      <path d="M500 340c6-8 13-8 19 0-6 5-13 5-19 0z" />
      <path d="M556 378c7-10 16-10 23 0-7 6-16 6-23 0z" />
      <path d="M602 348c6-8 13-8 19 0-6 5-13 5-19 0z" />
      <path d="M256 316c5-7 12-7 17 0-5 4-12 4-17 0z" />
    </g>

    <!-- ===== 前景作物（左侧） ===== -->
    <g transform="translate(14 0)">
      <path
        d="M62 482c-4-70-8-142 12-212"
        fill="none"
        stroke="#1b7d55"
        stroke-width="9"
        stroke-linecap="round"
      />
      <path
        d="M72 372c-34-18-58-48-62-86 38 16 60 46 66 78z"
        fill="url(#lh-leaf-dark)"
        stroke="#0e6a46"
        stroke-width="2.4"
        stroke-linejoin="round"
      />
      <path d="M66 360c-22-20-38-42-48-64" fill="none" stroke="#8fe3bb" stroke-width="2.4" stroke-linecap="round" opacity="0.7" />
      <path
        d="M74 332c30-26 60-40 92-42-20 34-52 54-88 58z"
        fill="url(#lh-leaf)"
        stroke="#0e6a46"
        stroke-width="2.4"
        stroke-linejoin="round"
      />
      <path d="M84 324c24-18 48-28 70-32" fill="none" stroke="#b7f0d4" stroke-width="2.4" stroke-linecap="round" opacity="0.75" />
      <path
        d="M74 294c-16-30-12-64 10-92 16 30 12 64-2 88z"
        fill="url(#lh-leaf)"
        stroke="#0e6a46"
        stroke-width="2.4"
        stroke-linejoin="round"
      />
      <path d="M76 284c-2-22 2-44 10-64" fill="none" stroke="#b7f0d4" stroke-width="2.2" stroke-linecap="round" opacity="0.75" />
      <path
        d="M64 426c-32-10-58-34-72-66 38 10 62 32 78 58z"
        fill="url(#lh-leaf-dark)"
        stroke="#0e6a46"
        stroke-width="2.4"
        stroke-linejoin="round"
      />
      <path
        d="M66 424c34-14 66-18 98-12-26 26-60 38-96 32z"
        fill="url(#lh-leaf)"
        stroke="#0e6a46"
        stroke-width="2.4"
        stroke-linejoin="round"
      />
    </g>

    <!-- 画面底部草丛剪影 -->
    <g fill="#0f7a52" opacity="0.85">
      <path d="M0 480c14-22 28-30 42-34-6 14-8 24-8 34z" />
      <path d="M24 480c10-18 22-26 36-30-8 12-12 22-14 30z" />
      <path d="M590 480c10-20 22-30 36-34-6 14-8 24-8 34z" />
      <path d="M616 480c10-16 20-24 30-26-6 10-8 18-8 26z" />
    </g>

    <!-- ===== 太阳能监测立杆 ===== -->
    <g>
      <!-- 阴影 -->
      <ellipse cx="426" cy="442" rx="62" ry="10" fill="#0d6a47" opacity="0.18" />
      <!-- 立杆 -->
      <rect
        x="421"
        y="146"
        width="13"
        height="286"
        rx="6.5"
        fill="url(#lh-pole)"
        stroke="#1b5842"
        stroke-width="2.8"
      />
      <path d="M426 158v256" stroke="#ffffff" stroke-width="2" stroke-linecap="round" opacity="0.7" />
      <!-- 电池/控制盒 -->
      <rect
        x="386"
        y="388"
        width="84"
        height="54"
        rx="14"
        fill="#ffffff"
        stroke="#1b5842"
        stroke-width="3"
      />
      <rect x="395" y="398" width="66" height="34" rx="9" fill="#eef8f2" />
      <circle cx="406" cy="415" r="4.2" fill="#16b877" stroke="#0c7a50" stroke-width="1.6" />
      <path d="M416 410h32M416 420h22" stroke="#7fb59f" stroke-width="2.6" stroke-linecap="round" />
      <!-- 太阳能板 -->
      <path
        d="M368 66l88-14 28 40-88 16z"
        fill="url(#lh-panel)"
        stroke="#1b5842"
        stroke-width="3"
        stroke-linejoin="round"
      />
      <g fill="none" stroke="#d6efff" stroke-width="1.7" opacity="0.85">
        <path d="M375 76l88-14" />
        <path d="M382 87l88-15" />
        <path d="M389 97.5l88-15" />
        <path d="M412 59l28 41" />
        <path d="M441 54.5l28 41" />
      </g>
      <path d="M380 78l52-8" stroke="#ffffff" stroke-width="2.4" stroke-linecap="round" opacity="0.4" />
      <!-- 太阳能板支架 -->
      <path d="M426 112v38" stroke="#1b5842" stroke-width="4" stroke-linecap="round" />

      <!-- LoRa 天线与信号弧 -->
      <path
        d="M437 112c3-22 6-42 8-62"
        fill="none"
        stroke="#1b5842"
        stroke-width="3.4"
        stroke-linecap="round"
      />
      <circle cx="445" cy="44" r="5.5" fill="#f0a020" stroke="#1b5842" stroke-width="2.4" />
      <g fill="none" stroke="#f0a020" stroke-width="3.4" stroke-linecap="round">
        <path d="M455 27a20 20 0 0 1 3 29" />
        <path d="M461 17a32 32 0 0 1 5 46" opacity="0.8" />
        <path d="M467 7a44 44 0 0 1 7 63" opacity="0.55" />
      </g>

      <!-- 摄像头云台 -->
      <path d="M432 124h26" stroke="#1b5842" stroke-width="5" stroke-linecap="round" />
      <g transform="rotate(-9 430 130)">
        <rect
          x="404"
          y="108"
          width="88"
          height="44"
          rx="13"
          fill="#215a44"
          stroke="#123b2c"
          stroke-width="3"
        />
        <rect x="414" y="115" width="64" height="11" rx="5.5" fill="#3d7d62" opacity="0.85" />
        <rect
          x="386"
          y="113"
          width="25"
          height="34"
          rx="9"
          fill="#17402f"
          stroke="#123b2c"
          stroke-width="3"
        />
        <circle cx="392" cy="130" r="10.5" fill="#0d2c21" />
        <circle cx="392" cy="130" r="6" fill="#66cdff" />
        <circle cx="390" cy="128" r="2.1" fill="#ffffff" opacity="0.9" />
        <circle cx="478" cy="130" r="3.8" fill="#16b877" />
      </g>

      <!-- 摄像头视野：指向田间目标 -->
      <path d="M397 134L134 337l92 76z" fill="url(#lh-cone)" />
      <g
        fill="none"
        stroke="#e38f12"
        stroke-width="2.2"
        stroke-linecap="round"
        stroke-dasharray="6 7"
        opacity="0.7"
      >
        <path d="M394 136L138 335" />
        <path d="M401 143l96 70" />
      </g>
    </g>

    <!-- ===== 目标大叶片 + 被识别的害虫 ===== -->
    <g>
      <path
        d="M92 430c28-58 96-92 170-88 0 58-44 112-116 122-22 3-42-8-54-34z"
        fill="url(#lh-leaf)"
        stroke="#0d6d49"
        stroke-width="2.8"
        stroke-linejoin="round"
      />
      <path
        d="M116 430c48-30 96-56 146-72"
        fill="none"
        stroke="#b9f0d5"
        stroke-width="2.6"
        stroke-linecap="round"
        opacity="0.8"
      />
      <g fill="none" stroke="#9de8c4" stroke-width="2" stroke-linecap="round" opacity="0.65">
        <path d="M148 414c10-14 12-26 10-38" />
        <path d="M186 392c8-12 10-22 8-32" />
        <path d="M158 420c16 2 28-2 38-10" />
        <path d="M196 398c14 0 26-6 34-14" />
      </g>

      <!-- 害虫：圆润的手绘小虫 -->
      <g transform="translate(176 376) rotate(-14)">
        <g stroke="#24131c" stroke-width="2.2" stroke-linecap="round">
          <path d="M-10 12l-5 9M2 14l-1 10M12 10l6 8" />
        </g>
        <ellipse
          cx="0"
          cy="0"
          rx="20"
          ry="15"
          fill="#ef5a6f"
          stroke="#8f2433"
          stroke-width="2.4"
        />
        <path d="M0-14c3 8 3 20 0 28" stroke="#8f2433" stroke-width="1.6" opacity="0.5" />
        <circle cx="-7" cy="-5" r="3.4" fill="#8f2433" />
        <circle cx="7" cy="-6" r="3" fill="#8f2433" />
        <circle cx="-5" cy="6" r="2.8" fill="#8f2433" />
        <circle cx="9" cy="5" r="3.2" fill="#8f2433" />
        <ellipse cx="-3" cy="-7" rx="8" ry="3.6" fill="#ffffff" opacity="0.28" />
        <circle cx="-20" cy="0" r="8" fill="#3b2230" stroke="#24131c" stroke-width="2.2" />
        <path
          d="M-24-6c-8-8-11-10-16-12M-24 6c-9 5-12 7-17 9"
          fill="none"
          stroke="#24131c"
          stroke-width="2"
          stroke-linecap="round"
        />
        <circle cx="-29" cy="-15" r="2.2" fill="#24131c" />
        <circle cx="-31" cy="11" r="2.2" fill="#24131c" />
        <circle cx="-23" cy="-2" r="1.8" fill="#ffffff" />
      </g>

      <!-- 识别框与标签 -->
      <rect x="134" y="337" width="96" height="78" rx="10" fill="#f0a020" opacity="0.1" />
      <rect
        x="134"
        y="337"
        width="96"
        height="78"
        rx="10"
        fill="none"
        stroke="#f0a020"
        stroke-width="2"
        stroke-dasharray="6 6"
        opacity="0.9"
      />
      <g fill="none" stroke="#e58f0d" stroke-width="4.4" stroke-linecap="round">
        <path d="M136 355v-8a10 10 0 0 1 10-10h10" />
        <path d="M210 337h10a10 10 0 0 1 10 10v8" />
        <path d="M230 397v8a10 10 0 0 1-10 10h-10" />
        <path d="M156 415h-10a10 10 0 0 1-10-10v-8" />
      </g>
      <path d="M180 326v11" stroke="#f0a020" stroke-width="2.4" stroke-linecap="round" stroke-dasharray="3 4" />
      <g>
        <rect
          x="118"
          y="294"
          width="112"
          height="32"
          rx="10"
          fill="#ffffff"
          stroke="#f0a020"
          stroke-width="2.2"
        />
        <circle cx="134" cy="310" r="4.4" fill="#0f955f" />
        <text
          x="145"
          y="315"
          fill="#10261b"
          font-size="13.5"
          font-weight="700"
          font-family="'Inter', 'PingFang SC', 'Microsoft YaHei', sans-serif"
        >
          {{ t('login.artLabel') }}
        </text>
      </g>
    </g>

    <!-- ===== 点缀：蝴蝶与星点 ===== -->
    <g transform="translate(286 196) rotate(-12)">
      <path
        d="M0 0c-12-16-26-18-30-8-4 9 8 18 30 8z"
        fill="#ffd36e"
        stroke="#d98b14"
        stroke-width="2"
        stroke-linejoin="round"
      />
      <path
        d="M0 0c12-16 26-18 30-8 4 9-8 18-30 8z"
        fill="#ffe4a6"
        stroke="#d98b14"
        stroke-width="2"
        stroke-linejoin="round"
      />
      <path d="M0 0c-6 10-14 14-20 12M0 0c6 10 14 14 20 12" fill="none" stroke="#d98b14" stroke-width="1.8" stroke-linecap="round" />
      <path d="M0-2v10" stroke="#6b4415" stroke-width="2.2" stroke-linecap="round" />
    </g>
    <g fill="#ffffff" opacity="0.75">
      <circle cx="246" cy="130" r="3" />
      <circle cx="322" cy="54" r="2.4" />
      <circle cx="590" cy="164" r="2.8" />
      <circle cx="612" cy="132" r="2" />
      <circle cx="160" cy="164" r="2.2" />
    </g>
    <g fill="#f0a020" opacity="0.7">
      <circle cx="306" cy="236" r="2.4" />
      <circle cx="404" cy="292" r="2.2" />
    </g>
    </g>
  </svg>
</template>

<style scoped>
.login-hero-art {
  display: block;
  width: 100%;
  max-width: 610px;
  height: auto;
  margin-top: 2px;
  filter: drop-shadow(0 26px 40px rgba(15, 80, 55, 0.14));
}
</style>
