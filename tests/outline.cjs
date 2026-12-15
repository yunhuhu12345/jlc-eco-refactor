const scan = require('../scripts/studio_scan.js');
const {outline, outline_reason, rows} = scan.parse(require('node:fs').readFileSync(0, 'utf8'), 'board');
console.log(JSON.stringify({outline, outline_reason, layer:rows[0].layer}));
