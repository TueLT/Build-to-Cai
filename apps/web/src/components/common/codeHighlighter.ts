import { createLowlight } from 'lowlight';
import bash from 'highlight.js/lib/languages/bash';
import javascript from 'highlight.js/lib/languages/javascript';
import json from 'highlight.js/lib/languages/json';
import python from 'highlight.js/lib/languages/python';
import sql from 'highlight.js/lib/languages/sql';
import typescript from 'highlight.js/lib/languages/typescript';
import xml from 'highlight.js/lib/languages/xml';
import yaml from 'highlight.js/lib/languages/yaml';

/**
 * Bộ tô màu cú pháp (lowlight + vài ngôn ngữ hay gặp — bundle nhỏ hơn nhiều so với cả bộ `common` của highlight.js).
 * Chunk riêng, chỉ tải khi markdown đầu tiên có khối code ghi ngôn ngữ (xem rehypeCodeHighlight.ts).
 */
export const lowlight = createLowlight({ bash, javascript, json, python, sql, typescript, xml, yaml });
