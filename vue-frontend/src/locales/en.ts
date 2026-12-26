import type { MessageSchema } from './zh-CN'

const en: MessageSchema = {
  app: {
    title: 'Pest & Disease Recognition & Monitoring',
    shortTitle: 'Pest & Disease Monitor',
    tagline: 'Detect · Monitor · Alert'
  },
  common: {
    confirm: 'Confirm',
    cancel: 'Cancel',
    language: 'Interface language'
  },
  api: {
    unreachable:
      'Cannot connect to the backend. Check that start_all.py is running and port 8000 is not in use by something else. In single-port mode, also check that you have run npm run build in vue-frontend to create dist.',
    unreachableStatus: '{hint} (HTTP {status})',
    timeout: 'The request timed out. Check that the backend is running',
    requestFailed: 'Request failed'
  },
  nav: {
    label: 'Main navigation',
    unackedAlerts: 'Unacknowledged alerts: {count}',
    detect: { title: 'Detection', hint: 'Images, video and camera' },
    history: { title: 'History', hint: 'Tasks and report export' },
    dashboard: { title: 'Dashboard', hint: 'Classes and trends' },
    alerts: { title: 'Alerts', hint: 'Threshold alerts' },
    models: { title: 'Models', hint: 'Registry and switching' },
    species: {
      title: 'Knowledge base',
      hint: 'Pest and disease profiles',
      hintCount: 'Recognised classes: {count}'
    },
    devices: { title: 'My devices', hint: 'Pairing and live view' },
    device: { title: 'Device status', hint: 'Temperature and captures' },
    settings: { title: 'Settings', hint: 'Account and backend' }
  },
  page: {
    login: 'Log in',
    modelsEdge: 'Switch model',
    deviceDetail: 'Device details',
    notFound: 'Page not found',
    mobileAlerts: 'Alerts',
    mobileAlertDetail: 'Alert details',
    mobileRecords: 'Records',
    mobileRecordDetail: 'Record details',
    mobileMe: 'Me'
  },
  header: {
    expandNav: 'Expand navigation',
    collapseNav: 'Collapse navigation',
    systemStatus: 'System status',
    goModels: 'Go to Models',
    goDetect: 'Go to Detection',
    subtitle: {
      detect: 'Identify and record pests',
      history: 'Records and reports',
      dashboard: 'Trends and classes',
      alerts: 'Threshold alerts',
      models: 'Register and compare',
      species: 'Classes and control tips',
      devices: 'Paired Raspberry Pis',
      device: 'Status of this device'
    },
    backend: {
      checking: 'Checking backend…',
      offline: 'Backend offline',
      ready: 'Online · model loaded',
      noModel: 'Online · no model',
      aria: 'Backend status: {status}. Click for details',
      popTitle: 'Backend status · {status}',
      unreachable: 'Cannot reach /api/health',
      version: 'Version {value}',
      device: 'Device {value}',
      deviceGpu: 'Device {value} · GPU available',
      deviceCpu: 'Device {value} · CPU',
      engine: 'Inference backend {value}',
      weights: 'Weights {value}',
      classes: 'Classes {count}',
      fellBack: '⚠ Backend fell back: {reason}',
      adviceChecking: 'Reading backend health…',
      adviceOffline:
        'Check that the backend service is running, then use the button below to view the model status. If it has only just started, wait a moment for it to come online.',
      adviceFallback:
        'The configured inference backend could not be enabled, so another one is in use. Detection still works, but speed and memory use may differ from what you expect.',
      adviceNoModel:
        'The backend is online but no weights are loaded. Choose and load a model on the Models page before starting detection.',
      adviceReady: 'The backend and model are working. You can start on the Detection page.'
    },
    fallback: {
      chip: 'Backend fell back',
      title: 'Inference backend fell back',
      hint: 'The configured inference backend could not be enabled, so the system switched to one that is available. Results are not affected, but speed and memory use may differ.'
    },
    live: {
      chip: 'Live: {status}',
      aria: 'Live channel status: {status}. Click for an explanation',
      popTitle: 'Live channel · {status}',
      hint: 'The live channel is used for real-time camera detection. “Off” is normal when the camera is not in use. If the camera is on but the channel keeps reconnecting, check whether another page is using it or the network has dropped out.',
      idle: 'Off',
      connecting: 'Connecting',
      open: 'Handshaking',
      ready: 'Live',
      reconnecting: 'Reconnecting',
      closed: 'Disconnected',
      error: 'Connection error',
      unknown: 'Unknown'
    },
    model: {
      notLoaded: 'Not loaded',
      aria: 'Current model: {name}. Click for details',
      popTitle: 'Current model · {name}',
      arch: 'Architecture {value}',
      hint: 'Switching models reloads the weights, which usually takes a few seconds. New detection requests may fail briefly, so wait for the current task to finish first.'
    },
    user: {
      openMenu: 'Open user menu',
      notSignedIn: 'Not logged in',
      accountId: 'Account ID {id}',
      account: 'Account and password',
      logout: 'Log out',
      logoutConfirm: 'Log out of this account? Unsaved detection results will not be kept.',
      logoutConfirmButton: 'Log out',
      loggedOut: 'Logged out',
      sessionExpired: 'Your session has expired. Please log in again'
    }
  },
  login: {
    heroTitle: 'One Raspberry Pi ',
    heroTitleAccent: 'watches a field',
    heroLead: 'Automatic field capture and recognition, with pests, alerts and records in one place.',
    artAlt:
      'Hand-drawn field monitoring scene: a camera on a solar-powered pole points at a crop leaf, then frames and identifies a pest',
    artLabel: 'Fruit fly 0.89',
    welcomeBack: 'Welcome back',
    createAccount: 'Create an account',
    loginLead: 'Log in to open the monitoring workspace',
    registerLead: 'Register to use all features',
    loginTab: 'Log in',
    registerTab: 'Register',
    username: 'Username',
    password: 'Password',
    confirmPassword: 'Confirm password',
    usernamePlaceholder: 'Enter your username',
    passwordPlaceholder: 'Enter your password',
    newUsernamePlaceholder: '3 to 32 characters',
    newPasswordPlaceholder: 'At least 6 characters',
    confirmPasswordPlaceholder: 'Enter the password again',
    submit: 'Log in',
    submitting: 'Logging in…',
    submitRegister: 'Register and log in',
    welcomeBackUser: 'Welcome back, {name}',
    welcomeUser: 'Welcome, {name}',
    accountCreated: 'Account “{name}” created. Logging in…',
    mobileHint:
      'Log in with the same account you use on the computer to see alerts and history on your phone.',
    mobileTip:
      'Page not opening or unable to connect? Check that the phone and computer are on the same Wi-Fi and that the service is running on the computer.',
    error: {
      title: 'That didn’t work',
      network: 'Cannot reach the server. Check that the backend is running',
      usernameTooShort: 'Username must be at least 3 characters',
      usernameTooLong: 'Username must be 32 characters or fewer',
      passwordTooShort: 'Password must be at least 6 characters',
      passwordTooLong: 'Password must be 64 characters or fewer',
      passwordMismatch: 'The passwords do not match',
      badCredentials: 'Incorrect username or password',
      badCredentialsDetail: 'First time here? Switch to “Register” to create an account',
      loginFailed: 'Login failed',
      registerFailed: 'Registration failed',
      registerFailedDetail: 'The username may already be taken. Try another one'
    }
  },
  errorBanner: {
    title: 'Request failed',
    copy: 'Copy details',
    copyLabel: 'Copy error details',
    copied: 'Error details copied',
    copyFailed: 'Copy failed. Please select the text manually',
    close: 'Dismiss error'
  }
}

export default en
