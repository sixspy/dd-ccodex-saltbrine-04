# 盐田晒卤结晶台（27-saltbrine）

**所属领域**：其它垂类 · 盐业晒卤结晶与堆坨发运

## 主链路

纳潮池账登记 → 蒸发池卤度采集 → 卤度快照封存 → 结晶出盐分级 → 堆坨入库 → 发运扣坨余盐

## 技术栈

- FastAPI + SQLite（`SALTBRINE_DB`）
- Vue 3 CDN 多页前台（全中文）
- 单服务 Docker，端口 **13140**

## 一键起栈

```bash
cd projects/27-saltbrine
docker compose up -d --build
```

浏览器访问 `http://127.0.0.1:13114/login`

## 本地开发

```bash
pip install -r requirements.txt
set SALTBRINE_DB=data/saltbrine.db
uvicorn app:app --host 127.0.0.1 --port 13140
pytest
```

## 账号

| 账号 | 口令 | 权限 |
|------|------|------|
| salter | brine-demo | 写 |
| viewer | brine-demo | 只读 |

## 空桩

- `backend/refract_stub.py` 外置折光盐度计
- `backend/humidity_stub.py` 滩面湿度仪

未接通时禁止用缓存顶替 live 读数。

## 后端模块

`store` `identity` `mutex` `policy` `tide_flow` `evaporate_flow` `evap_correction_flow` `brine_seal_flow` `crystal_flow` `mound_flow` `ship_flow` `refract_stub` `humidity_stub` `chronicle`

## 封存后禁改蒸发卤度点（saltbrine-04）

口径：**乙 —— 勘误只进影子草案，升正前正式点零改动**。

- 已封存卤度点直改一律 `409 SEALED_LOCKED`，正式点与封存快照零改动（`evaporate_flow.edit_brix`）。
- 勘误开影子草案 `sb_evap_correction`：记录封存版次与基准卤度，**双人交叉见证**（`witness_a != witness_b`）。
- 升正为原子操作：资源锁互斥 + 版次比对，升正后正式卤度点改写、封存版次 +1、`sealed_brix` 同步。
- 封存点栏显示泥印（泥印号 + 完好/脱落）与版次；封泥印脱落时勘误返回 `409 INK_MISMATCH`。
- 换印泥：`POST /api/seal/{id}/ink-change`，双人交叉见证，写 `sb_ink_change` 换印泥纪录，不改封存版次与卤度。

回归：

```bash
pytest tests/sb_f04_sealed_edit_jia.py tests/sb_f04_seal_ui_yi.py tests/sb_f04_edit_race.py
python scripts/race_sb_f04_post_seal.py
```