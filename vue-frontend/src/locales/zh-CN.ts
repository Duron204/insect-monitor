/**
 * Source locale: the default, the fallback, and the shape every other locale
 * is type-checked against. Add new keys here first.
 *
 * `@`, `{`, `}` and `|` have a special meaning in vue-i18n messages.
 */
const zhCN = {
  app: {
    title: '害虫与病虫害识别监测系统',
    shortTitle: '害虫与病虫害识别监测',
    tagline: '识别 · 监测 · 预警'
  },
  common: {
    confirm: '确认',
    cancel: '取消',
    language: '界面语言'
  },
  api: {
    unreachable:
      '无法连接后端服务。请确认已运行 start_all.py，且 8000 端口未被占用；若使用单端口模式，请确认已在 vue-frontend 下执行 npm run build 生成 dist。',
    unreachableStatus: '{hint}（HTTP {status}）',
    timeout: '请求超时，请检查后端服务是否运行',
    requestFailed: '请求失败'
  },
  nav: {
    label: '主导航',
    unackedAlerts: '{count} 条未确认告警',
    detect: { title: '检测台', hint: '单图 · 批量 · 视频 · 摄像头' },
    history: { title: '历史记录', hint: '任务列表与报告导出' },
    dashboard: { title: '统计看板', hint: '类别分布与趋势' },
    alerts: { title: '告警中心', hint: '阈值告警与确认' },
    models: { title: '模型管理', hint: '注册表与切换' },
    species: { title: '知识库', hint: '识别对象档案', hintCount: '{count} 类识别对象' },
    devices: { title: '我的设备', hint: '绑定与实时画面' },
    device: { title: '设备状态', hint: '本机温度与最近抓拍' },
    settings: { title: '设置', hint: '账号与后端信息' }
  },
  page: {
    login: '登录',
    modelsEdge: '模型切换',
    deviceDetail: '设备详情',
    notFound: '页面不存在',
    mobileAlerts: '告警',
    mobileAlertDetail: '告警详情',
    mobileRecords: '记录',
    mobileRecordDetail: '记录详情',
    mobileMe: '我的'
  },
  header: {
    expandNav: '展开导航栏',
    collapseNav: '收起导航栏',
    systemStatus: '系统状态',
    goModels: '前往模型管理',
    goDetect: '前往检测台',
    subtitle: {
      detect: '拍照识别 · 记录虫情',
      history: '检测记录 · 报告导出',
      dashboard: '虫情趋势 · 分类分布',
      alerts: '阈值告警 · 处置进度',
      models: '模型注册 · 切换与对比',
      species: '识别对象 · 防治要点',
      devices: '已绑定树莓派 · 实时画面',
      device: '本机运行状态'
    },
    backend: {
      checking: '检测后端…',
      offline: '后端离线',
      ready: '后端在线 · 模型已加载',
      noModel: '后端在线 · 未加载模型',
      aria: '后端状态：{status}，点击查看详情',
      popTitle: '后端状态 · {status}',
      unreachable: '无法连接 /api/health',
      version: '版本 {value}',
      device: '设备 {value}',
      deviceGpu: '设备 {value} · GPU 可用',
      deviceCpu: '设备 {value} · CPU',
      engine: '推理后端 {value}',
      weights: '权重 {value}',
      classes: '类别 {count} 个',
      fellBack: '⚠ 后端已回退：{reason}',
      adviceChecking: '正在读取后端健康信息…',
      adviceOffline:
        '请确认后端服务已启动，然后点击下方按钮查看模型状态；若服务刚启动，稍候片刻即可恢复。',
      adviceFallback:
        '配置的推理后端未能启用，已自动回退；检测仍可进行，但速度或内存表现可能与预期不同。',
      adviceNoModel:
        '检测后端已在线但尚未加载推理权重，请前往模型管理选择并加载模型后再开始检测。',
      adviceReady: '检测后端与模型均正常，可直接前往检测台开始识别。'
    },
    fallback: {
      chip: '后端已回退',
      title: '推理后端已回退',
      hint: '配置的推理后端未能启用，系统已自动回退到可用后端；不影响识别结果，但速度或内存占用可能不同。'
    },
    live: {
      chip: '实时通道 {status}',
      aria: '实时通道状态：{status}，点击查看说明',
      popTitle: '实时通道 · {status}',
      hint: '实时通道用于摄像头实时检测。未开启摄像头时显示“未启用”属正常；若摄像头已开启却一直重连，请检查是否在其他页面占用了实时通道或网络是否中断。',
      idle: '未启用',
      connecting: '连接中',
      open: '握手中',
      ready: '实时在线',
      reconnecting: '重连中',
      closed: '已断开',
      error: '连接异常',
      unknown: '未知'
    },
    model: {
      notLoaded: '未加载',
      aria: '当前模型：{name}，点击查看详情',
      popTitle: '当前模型 · {name}',
      arch: '架构 {value}',
      hint: '切换模型会重新加载权重，通常需要数秒，期间新的检测请求可能短暂失败；建议等当前任务结束后再切换。'
    },
    user: {
      openMenu: '打开用户菜单',
      notSignedIn: '未登录',
      accountId: '账号 ID {id}',
      account: '账号与密码',
      logout: '退出登录',
      logoutConfirm: '确认退出当前账号？未保存的检测结果不会自动保留。',
      logoutConfirmButton: '退出',
      loggedOut: '已退出登录',
      sessionExpired: '登录状态已失效，请重新登录'
    }
  },
  login: {
    heroTitle: '一台树莓派，',
    heroTitleAccent: '看住一片田',
    heroLead: '田间自动抓拍识别，虫情、告警与记录集中在一处。',
    artAlt: '手绘田间监测场景插画：太阳能监测杆上的摄像头对准作物叶片，自动框出并识别害虫',
    artLabel: '果蝇 0.89',
    welcomeBack: '欢迎回来',
    createAccount: '创建账号',
    loginLead: '登录后进入监测工作台',
    registerLead: '注册后即可使用全部功能',
    loginTab: '登录',
    registerTab: '注册',
    username: '用户名',
    password: '密码',
    confirmPassword: '确认密码',
    usernamePlaceholder: '请输入用户名',
    passwordPlaceholder: '请输入密码',
    newUsernamePlaceholder: '3 - 32 个字符',
    newPasswordPlaceholder: '至少 6 位',
    confirmPasswordPlaceholder: '再次输入密码',
    submit: '登录',
    submitting: '登录中…',
    submitRegister: '注册并登录',
    welcomeBackUser: '欢迎回来，{name}',
    welcomeUser: '欢迎，{name}',
    accountCreated: '账号「{name}」创建成功，正在登录…',
    mobileHint: '用电脑端同一个账号登录；登录后手机就能看告警和历史。',
    mobileTip: '打不开或提示连不上：确认手机和电脑在同一个 Wi-Fi，且电脑上已启动服务。',
    error: {
      title: '操作未成功',
      network: '无法连接服务器，请确认后端已启动',
      usernameTooShort: '用户名至少 3 个字符',
      usernameTooLong: '用户名最多 32 个字符',
      passwordTooShort: '密码至少 6 位',
      passwordTooLong: '密码最多 64 位',
      passwordMismatch: '两次输入的密码不一致',
      badCredentials: '用户名或密码不正确',
      badCredentialsDetail: '若为首次使用请先切换到「注册」创建账号',
      loginFailed: '登录失败',
      registerFailed: '注册失败',
      registerFailedDetail: '用户名可能已被占用，请更换后重试'
    }
  },
  errorBanner: {
    title: '请求失败',
    copy: '复制详情',
    copyLabel: '复制错误详情',
    copied: '错误详情已复制',
    copyFailed: '复制失败，请手动选择文本',
    close: '关闭错误提示'
  }
}

export default zhCN
export type MessageSchema = typeof zhCN
