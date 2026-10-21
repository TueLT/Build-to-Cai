// CloudFront Function (viewer-request) của bucket web (Spec 100 §3.5).
// - Đọc release hiện hành (git sha) từ KeyValueStore, khóa `release`; deploy/rollback chỉ đổi khóa này.
// - Asset (đường dẫn có đuôi file) → releases/<sha>/<đường dẫn>; route của SPA → releases/<sha>/index.html.
import cf from 'cloudfront';

const kvs = cf.kvs();
const SHA = /^[0-9a-f]{7,40}$/;

async function handler(event) {
  const request = event.request;
  let release;
  try {
    release = await kvs.get('release');
  } catch (error) {
    return { statusCode: 503, statusDescription: 'Service Unavailable' };
  }
  if (!SHA.test(release)) {
    return { statusCode: 503, statusDescription: 'Service Unavailable' };
  }
  const uri = request.uri;
  const last = uri.substring(uri.lastIndexOf('/') + 1);
  const isAsset = last.indexOf('.') > 0;
  request.uri = '/releases/' + release + (isAsset ? uri : '/index.html');
  return request;
}
