import { computed } from 'vue'
import { createI18n } from 'vue-i18n'
import elementEn from 'element-plus/es/locale/lang/en'
import elementZhCn from 'element-plus/es/locale/lang/zh-cn'
import en from '@/locales/en'
import zhCN, { type MessageSchema } from '@/locales/zh-CN'
import { readString, writeString } from '@/utils/storage'

/** To add a language: create its file in `locales/`, then register it in the three maps below. */
const messages = { 'zh-CN': zhCN, en }
export type AppLocale = keyof typeof messages

const ELEMENT_LOCALES = { 'zh-CN': elementZhCn, en: elementEn } satisfies Record<AppLocale, unknown>

export const LOCALE_OPTIONS: ReadonlyArray<{ value: AppLocale; label: string }> = [
  { value: 'zh-CN', label: '中文' },
  { value: 'en', label: 'English' }
]

const DEFAULT_LOCALE: AppLocale = 'zh-CN'
const LOCALE_KEY = 'ip_locale'

type LeafKeys<T, Prefix extends string = ''> = {
  [K in keyof T & string]: T[K] extends string
    ? `${Prefix}${K}`
    : LeafKeys<T[K], `${Prefix}${K}.`>
}[keyof T & string]

/** Every key in the zh-CN file, e.g. `nav.detect.title`. */
export type MessageKey = LeafKeys<MessageSchema>

function isAppLocale(value: string): value is AppLocale {
  return Object.hasOwn(messages, value)
}

function initialLocale(): AppLocale {
  const stored = readString(LOCALE_KEY)
  return isAppLocale(stored) ? stored : DEFAULT_LOCALE
}

export const i18n = createI18n({
  legacy: false,
  locale: initialLocale() as string,
  fallbackLocale: DEFAULT_LOCALE as string,
  messages: messages as Record<string, MessageSchema>
})

/**
 * Translate a message. Unlike vue-i18n's own `t`, an unknown key is a type error.
 * Reactive in templates and `computed`; outside those, call it when the text is needed
 * and don't store the result at module level.
 */
export function t(key: MessageKey, params: Record<string, unknown> = {}): string {
  return i18n.global.t(key, params)
}

export const locale = computed<AppLocale>(() => {
  const current = i18n.global.locale.value
  return isAppLocale(current) ? current : DEFAULT_LOCALE
})

export const elementLocale = computed(() => ELEMENT_LOCALES[locale.value])

/** Keep <html lang> in step for screen readers and browser translation. */
function syncDocumentLang(): void {
  document.documentElement.lang = locale.value
}

export function setLocale(value: AppLocale): void {
  i18n.global.locale.value = value
  writeString(LOCALE_KEY, value)
  syncDocumentLang()
}

syncDocumentLang()
