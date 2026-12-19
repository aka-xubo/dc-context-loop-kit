# 什么时候 mock

本文内容取自 mattpocock/skills 的 `tdd` 技能，示例代码保留原文的 TypeScript。

默认优先在**系统边界** mock：

- 外部 API，例如支付、邮件；
- 数据库（有时需要，优先使用测试库）；
- 时间和随机数；
- 文件系统（有时需要）。

通常避免 mock：

- 自己的类或模块；
- 内部协作者；
- 任何你能控制的东西。

## 让边界容易 mock

在系统边界上，把接口设计得容易 mock。

**1. 使用依赖注入**

把外部依赖作为参数传入，而不是在内部创建：

```typescript
// 容易 mock
function processPayment(order, paymentClient) {
  return paymentClient.charge(order.total);
}

// 难以 mock
function processPayment(order) {
  const client = new StripeClient(process.env.STRIPE_KEY);
  return client.charge(order.total);
}
```

**2. 优先使用 SDK 风格的接口，不用通用的 fetch 封装**

每个外部操作一个专门的函数，不要用一个带条件分支的通用函数：

```typescript
// 好：每个函数可以单独 mock
const api = {
  getUser: (id) => fetch(`/users/${id}`),
  getOrders: (userId) => fetch(`/users/${userId}/orders`),
  createOrder: (data) => fetch('/orders', { method: 'POST', body: data }),
};

// 坏：mock 时要在里面写条件逻辑
const api = {
  fetch: (endpoint, options) => fetch(endpoint, options),
};
```

SDK 风格的好处：

- 每个 mock 只返回一种结构；
- 测试准备中没有条件逻辑；
- 容易看出一个测试用到了哪些接口；
- 每个接口都有自己的类型。
