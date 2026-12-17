# 好测试与坏测试

本文内容取自 mattpocock/skills 的 `tdd` 技能，示例代码保留原文的 TypeScript。

## 好测试

**公共接口风格**：通过被测代码的公共接口测试，不 mock 内部部件。

```typescript
// 好：测试可观察的行为
test("user can checkout with valid cart", async () => {
  const cart = createCart();
  cart.add(product);
  const result = await checkout(cart, paymentMethod);
  expect(result.status).toBe("confirmed");
});
```

特征：

- 测试调用方关心的行为；
- 只使用公共 API；
- 内部重构后仍然通过；
- 描述做什么，不描述怎么做；
- 每个测试一个逻辑断言。

## 坏测试

**实现耦合**：测试绑定在内部结构上。

```typescript
// 坏：测试实现细节
test("checkout calls paymentService.process", async () => {
  const mockPayment = jest.mock(paymentService);
  await checkout(cart, payment);
  expect(mockPayment.process).toHaveBeenCalledWith(cart.total);
});
```

危险信号：

- mock 内部协作者；
- 测试私有方法；
- 断言调用次数或调用顺序；
- 行为没变，重构后测试却断了；
- 测试名描述怎么做，而不是做什么；
- 绕过接口，用外部手段验证。

## 不属于 TDD 的验证

启动真实应用和依赖服务，调用真实 HTTP 接口，操作页面，执行跨服务流程或验证部署结果，属于功能验收。它们由 `issue-verify` 根据计划中的业务验收目标执行，不作为 TDD 的默认测试范围。

```typescript
// 坏：绕过接口验证
test("createUser saves to database", async () => {
  await createUser({ name: "Alice" });
  const row = await db.query("SELECT * FROM users WHERE name = ?", ["Alice"]);
  expect(row).toBeDefined();
});

// 好：通过接口验证
test("createUser makes user retrievable", async () => {
  const user = await createUser({ name: "Alice" });
  const retrieved = await getUser(user.id);
  expect(retrieved.name).toBe("Alice");
});
```

**同义反复**：期望值复述了实现，测试必然通过。

```typescript
// 坏：期望值用和被测代码相同的方式计算
test("calculateTotal sums line items", () => {
  const items = [{ price: 10 }, { price: 5 }];
  const expected = items.reduce((sum, i) => sum + i.price, 0);
  expect(calculateTotal(items)).toBe(expected);
});

// 好：期望值是独立得出的已知字面量
test("calculateTotal sums line items", () => {
  expect(calculateTotal([{ price: 10 }, { price: 5 }])).toBe(15);
});
```

期望值必须来自独立的事实来源：已知正确的字面量、手算的例子，或计划中写明的预期结果。
