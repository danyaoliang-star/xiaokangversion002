/** The Android host owns the system save dialog; browser behavior stays unchanged. */
declare global {
  interface Window {
    JiaheAndroid?: { savePdf: (base64: string, name: string) => void; health: (action: string, scopes: string, id: string) => void; openServerSettings?: () => void }
    jiaheHandleBack?: () => boolean
  }
}
export async function saveAndroidPdf(blob: Blob, name: string): Promise<boolean> {
  if (!window.JiaheAndroid) return false
  if (blob.size > 30 * 1024 * 1024) throw new Error('PDF 文件过大')
  const encoded = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '')
    reader.onerror = () => reject(new Error('无法读取 PDF'))
    reader.readAsDataURL(blob)
  })
  window.JiaheAndroid.savePdf(encoded, name)
  return true
}
