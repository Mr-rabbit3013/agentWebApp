// makedeal.test.js

const API_URL = 'http://192.168.102.53:5000/api/makedeal/start';

// 1. 构造合规的测试数据
const getValidDealPayload = () => ({
  Chair0: "1|14|27|2|15|28|3|16|29|4|17|30|5|11|12|49|0",
  Chair1: "9|22|35|10|23|36|24|37|50|25|38|51|40|39|19|42|46",
  Chair2: "18|31|44|6|32|45|7|33|20|8|21|34|48|26|41|47|43",
  Bottom: "13|52|53",
  Total: "1|9|18|14|22|31|27|35|44|2|10|6|15|23|32|28|36|45|3|24|7|16|37|33|29|50|20|4|25|8|17|38|21|30|51|34|5|40|48|11|39|26|12|19|41|49|42|47|46|0|43|13|52|53",
  RazzValue: 12,
  Banker: 1,
});

// 2. 极简的原生断言工具
function assert(condition, message) {
  if (condition) {
    console.log(`✅ [通过] ${message}`);
  } else {
    console.error(`❌ [失败] ${message}`);
  }
}

// 3. 封装原生 Fetch 请求
async function postMakeDealStart(payload) {
  const response = await fetch(API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  });
  return await response.json();
}

// 4. 测试用例执行
async function runTests() {
  console.log('--- 开始发牌配置接口测试 ---');

  // 测试1: 正常场景
  const res1 = await postMakeDealStart(getValidDealPayload());
  assert(res1.success === true, '正常场景: 应返回 success: true');
  assert(res1.message === '发牌配置写入成功', '正常场景: 提示语应正确');

  // 测试2: 缺少必填字段
  const payload2 = getValidDealPayload();
  delete payload2.Chair0;
  const res2 = await postMakeDealStart(payload2);
  assert(res2.success === false, '异常场景: 缺少 Chair0 应返回 false');
  assert(res2.message.includes('缺少必填字段'), '异常场景: 应提示缺少必填字段');

  // 测试3: 牌号超出范围
  const payload3 = getValidDealPayload();
  payload3.Chair0 = payload3.Chair0.replace('1|', '54|');
  const res3 = await postMakeDealStart(payload3);
  assert(res3.success === false, '异常场景: 牌号越界应返回 false');

  // 测试4: 字段内有重复
  const payload4 = getValidDealPayload();
  payload4.Chair0 = "1|1|27|2|15|28|3|16|29|4|17|30|5|11|12|49|0";
  const res4 = await postMakeDealStart(payload4);
  assert(res4.success === false, '异常场景: 字段内有重复牌号应返回 false');

  // 测试5: Total 集合不一致
  const payload5 = getValidDealPayload();
  payload5.Total = payload5.Total.split('|').slice(0, -1).join('|');
  const res5 = await postMakeDealStart(payload5);
  assert(res5.success === false, '异常场景: Total 集合不一致应返回 false');

  console.log('--- 测试执行完毕 ---');
}

// 启动测试
runTests();