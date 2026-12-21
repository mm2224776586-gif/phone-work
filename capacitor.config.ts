import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'com.phonework.grokbot',
  appName: 'Phone Bot',
  webDir: 'dist',
  server: {
    androidScheme: 'https',
    cleartext: true,
  },
  android: {
    backgroundColor: '#fcfcfc',
    allowMixedContent: true,
  },
}

export default config
