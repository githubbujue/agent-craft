export const KNOWLEDGE_UPLOAD_ACCEPT = '.txt,.md,.pdf,.docx,.csv,.png,.jpg,.jpeg';

export function uploadErrorMessage(error) {
  const status = error?.response?.status;
  if (status === 400) return '上传请求无效，请选择非空文件并检查文件名';
  if (status === 413) return '文件超过服务端上传大小限制';
  if (status === 415) return '不支持的文档格式，请选择 TXT、MD、PDF、DOCX、CSV 或支持的图片';
  if (status === 422) return '文件内容无法解析或没有可索引文本，请检查文件格式和编码';
  return '上传失败，请稍后重试';
}
