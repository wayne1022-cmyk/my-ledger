# 我的記帳本（完成版）

複式簿記記帳 ＋ 預算 ＋ 投資市價評價 ＋ 晨報 ＋ 年金／退休試算 ＋ iPhone Widget

```
 手機網頁（GitHub Pages）        Supabase 雲端資料庫            Mac（Python）
 ┌────────────────────┐        ┌────────────────────┐       ┌──────────────────────┐
 │記帳 預算 投資 晨報 工具│ ◀────▶ │ 分錄・預算・持股・股價 │ ◀───▶ │ main.py 選單／報表     │
 └────────────────────┘        │ 晨報・借貸平衡檢查    │       │ brief_import.py 晨報   │
          ▲                    └────────────────────┘       └──────────────────────┘
          │ widget-data.json             ▲
 ┌────────────────────┐                 │ 每天抓收盤價、每小時更新 widget
 │ iPhone 小工具 ×2     │        GitHub Actions（prices.yml、site.yml）
 └────────────────────┘
```

## 功能一覽

| 功能 | 手機 | Mac `main.py` | 說明 |
|---|---|---|---|
| 記帳 | 記帳分頁 | 4、5 | 自動產生借貸分錄；記支出時顯示該類別預算剩多少 |
| 報表 | — | 8～11 | 試算表、資產負債表、損益表、財務健康檢查 |
| 預算 | 預算分頁 | 12、13 | 各類別預算 vs 實際、差額；手機「✎ 編輯預算」可直接修改 |
| 類別 | 記帳分頁 | 24 | 類別按鈕最後的「＋ 新增」；長按類別可改名或停用 |
| 帳戶與對帳 | 資產分頁 | 23～25 | 新增銀行／電子支付／信用卡，輸入實際餘額對帳 |
| 投資 | 資產分頁 | 14～18 | 持股、每日收盤價、市價評價（1209／3201） |
| 晨報 | 晨報分頁 | 19、20 | 匯入每日金融市場晨報，產生「與我相關」 |
| 年金計算 | 工具分頁 | 21 | PMT、PV（另有 FV、房貸攤還比較、寬限期） |
| 退休設算 | 工具分頁 | 22 | 反推需要的報酬率＋蒙地卡羅 5,000 次 |
| Widget | iPhone 主畫面 | — | 本月預算進度、記帳提醒（兩個小尺寸） |

---

## 安裝步驟

### 1. Mac 準備 Python

```bash
python3 --version     # 3.9 以上即可，建議 3.11+
```

### 2. 建立 Supabase 專案

<https://supabase.com> 註冊 → **New project**，Region 選 **Northeast Asia (Tokyo)**，記下 **Database Password**。

### 3. 建立資料表

Supabase 左側 **SQL Editor**，**依序**貼上並執行：

| 檔案 | 內容 |
|---|---|
| `sql/01_schema.sql` | 科目、分錄表頭、分錄明細 |
| `sql/02_functions.sql` | 借貸平衡檢查、手機記帳函式 |
| `sql/03_seed_accounts.sql` | 學生版科目表 |
| `sql/04_security.sql` | 手機頁面權限 |
| `sql/05_extensions.sql` | 預算（含預設值）、持股、股價、匯率、晨報 |
| `sql/06_manage.sql` | 手機新增類別／帳戶、修改預算、銀行對帳 |
| `sql/07_brief_sections.sql` | 晨報各地區新聞與連結 |

### 4. Mac 連上資料庫

Supabase 上方 **Connect** → **Session pooler**，複製連線字串。

```bash
cd ~/Downloads/ledger
cp .env.example .env
open -e .env                    # 貼上連線字串，[YOUR-PASSWORD] 換成資料庫密碼

python3 -m venv .venv
source .venv/bin/activate       # 每次開新終端機都要執行
pip install -r requirements.txt

python check_crud.py            # 應顯示 12/12 通過
python main.py
```

### 5. 開帳與設定持股

`main.py` → **5 多行分錄**，記下目前的存款、現金、負債：

```
摘要：期初開帳
  1102 借 30000      ← 銀行存款
  1101 借 2000       ← 現金
  2201 貸 10000      ← 學貸
  3101 貸 22000      ← 期初淨值（＝資產 − 負債）
```

有股票或 ETF 的話：**15 新增持股**（例：`0050`、市場 `TW`、科目 `1202`）→ **16 買進**（股數、成交金額、手續費），再執行 **18 更新收盤價並評價**。
已經持有、不想補記交易的話，一樣用「買進」記一筆，交易日填當初買的日期，付款帳戶填 `3101 期初淨值`。

### 6. 手機記帳頁的帳號與設定

1. Supabase **Authentication → Users → Add user**，輸入 Email、密碼，勾選 **Auto Confirm User**。
2. **Authentication → Sign In / Providers**，關掉 **Allow new users to sign up**。
3. **Project Settings → API Keys**，把 Project URL 和 **anon／publishable key** 填進 `mobile/config.js`。
   ⚠️ 不可放 service_role／secret key 或資料庫密碼。

### 7. 上傳到 GitHub（自動排程＋手機網址）

整個 `ledger` 資料夾放進一個 **Public** repository，名稱用 **`my-ledger`**（Widget 已設定讀取 `https://wayne1022-cmyk.github.io/my-ledger/`）。
`.gitignore` 已排除 `.env`、`.venv`、備份檔，**資料庫密碼不會被上傳**。

最簡單的方式是 [GitHub Desktop](https://desktop.github.com)：File → Add Local Repository → 選 `ledger` → Publish repository（取消勾選 Keep this code private，名稱 `my-ledger`）。

或用終端機：

```bash
cd ~/Downloads/ledger
git init && git add . && git commit -m "my ledger"
git branch -M main
git remote add origin https://github.com/wayne1022-cmyk/my-ledger.git
git push -u origin main
```

接著在 GitHub 的 repository 頁面：

1. **Settings → Secrets and variables → Actions → New repository secret**
   名稱 `DATABASE_URL`，值和 `.env` 裡的連線字串相同。
2. **Settings → Pages → Build and deployment → Source** 選 **GitHub Actions**。
3. **Actions** 分頁 → 左邊 **site** → **Run workflow**（要更新股價就跑 **prices**），跑一次確認成功（綠勾）。

完成後：
- 手機網址：`https://wayne1022-cmyk.github.io/my-ledger/`
- 排程（台北時間）：週一～五 14:40 抓台股收盤、週二～六 06:40 抓美股收盤並評價；每天 08:05～23:05 每小時更新 Widget 資料。

> GitHub 規定：公開 repository 連續 60 天沒有任何 commit，排程會被自動停用，到 Actions 分頁按 Enable 即可恢復。

### 8. 加到手機主畫面

Safari 打開手機網址 → 分享 → **加入主畫面**。網址加上 `#budget`、`#invest` 等可以直接開啟某個分頁。

### 9. iPhone Widget

兩個 Widget（**本月預算進度**、**記帳提醒**）已經做好，存在你的 Claude Artifacts 裡。
在 iPhone 的 Claude App（需 iOS 26.4 以上、最新版 App）打開它們 → 允許讀取 `wayne1022-cmyk.github.io` → 長按主畫面 → 編輯 → 加入小工具 → Claude → Widgets，選擇要放的 Widget。

- Widget 讀的是 `widget-data.json`，**只含百分比與筆數，不含金額**（因為 GitHub Pages 是公開網址）。想顯示剩餘金額，在 GitHub **Settings → Secrets and variables → Actions → Variables** 新增 `WIDGET_SHOW_AMOUNTS` = `1`。
- 記帳提醒：晚上 8 點後還沒記帳會改成提醒；按「＋」直接打開手機記帳頁。

### 10. 晨報（自動同步）

「每日全球金融市場晨報」排程任務每天早上寄出 Gmail 後，會把重點存成 `briefs/YYYY-MM-DD.json` 推到這個 repository。
推上來會觸發 GitHub Actions 執行 `python brief_import.py --from-repo`，匯入 Supabase 並依你的帳產生「與我相關」，
手機晨報分頁約 08:30～09:00 後就會出現當天的三大重點、與我相關、各地區新聞（點標題看原文）、美股收盤與財金日曆。

- 「與我相關」存在 Supabase，不會出現在公開的 `briefs/` 資料夾。
- 晨報推播的最後會寫「記帳本：已同步」或「同步失敗（原因）」。
- 同步失敗的那天，仍可手動匯入：Gmail 下載該封郵件（⋮ → 下載郵件），執行 `python brief_import.py ~/Downloads/`。
- 規則在 `app/brief.py` 的 `PERSONAL_RULES`，可自行增修；格式說明見 `briefs/README.md`。

---

## 自訂類別、帳戶與對帳

- **新增類別**：記帳頁類別按鈕最後的「＋ 新增」。費用類別可以順便設每月預算。代碼自動編（費用 5111 起、收入 4106 起）。
- **新增帳戶**：資產頁「＋ 新增帳戶」，或記帳頁付款帳戶下拉選單最後的「＋ 新增帳戶…」。可選銀行（1110 起）、電子支付（1150 起）、現金（1180 起）、信用卡（2103 起）、貸款（2202 起），並輸入目前餘額，系統會記一筆期初分錄（對方：3101 期初淨值）。
- **改名／停用**：長按類別按鈕或帳戶列。停用不刪除，過去的帳會保留；用同樣名稱再新增就會重新啟用。系統科目（期初淨值、評價調整等）不能停用。
- **對帳**：資產頁點帳戶 → 輸入銀行 App 顯示的實際餘額。有差額會自動記「對帳調整」：錢變少記 5199 其他支出、變多記 4199 其他收入（信用卡、貸款相反）。超過 30 天沒對帳會標黃色，建議每月對一次。
- **修改預算**：預算頁「✎ 編輯預算」→ 改金額、點「必要／彈性」切換 → 選「每月預設」或「只改本月」→ 儲存。

## 平常怎麼用

| 情境 | 做法 |
|---|---|
| 消費、收入、轉帳 | 手機記帳分頁 |
| 看本月還能花多少 | 手機預算分頁，或主畫面 Widget |
| 買賣股票 | `main.py` 16／17（自動更新持股並記分錄） |
| 記錯了 | `main.py` 7 沖銷後重記 |
| 每月確認存款 | 手機資產頁點帳戶 → 輸入實際餘額 |
| 每天早上 | 手機晨報分頁（自動同步） |
| 月底 | `main.py` 8～12 看報表與預算 |
| 備份 | `python backup.py` → `backups/` 下的 SQLite 檔 |

## 設計說明

**預算預設值（元／月，學生在外租屋）**：必要支出——餐飲 6,000、房租水電 8,000（住家裡請改 0）、交通 1,200、電信 600、學雜書籍 1,000、醫療 500；彈性支出——娛樂訂閱 1,500、服飾 1,000、日用品 800、其他 1,000。合計 21,600。用 `main.py` 13 或 Supabase 的 `budget_defaults` 表調整；開學月等特殊月份用「只改某個月」。燈號：使用率高於時間進度 15 個百分點為 🟡，超過 100% 為 🔴。

**市價評價分錄**：1201／1202 記成本（含買進手續費），1209 金融資產評價調整記「市值 − 成本」，對應 3201 未實現評價損益（權益）。每次抓價只調整差額，例如市值上漲 3,161：借 1209 3,161／貸 3201 3,161。賣出以平均成本沖銷，差額記 4105 投資處分損益，手續費與證交稅記 5110。

**退休設算**：退休前每年底投入（每月投入 × 12，每年成長），退休後每年初提領（每月應有收入 − 勞保勞退，隨通膨成長）。報酬假設：股票 7%／波動 16%、債券 3%／6%、現金 1.5%／0.5%（對數常態、相關係數 0.1／0.2，每年再平衡）。結果會顯示需要的報酬率、配置的長期複利報酬、成功率，以及達到 80% 成功率需要的每月投入。這只是個人試算，不構成投資建議。

**股價來源**：上市（證交所 OpenAPI）、上櫃（櫃買中心 OpenAPI）、美股與匯率（Yahoo Finance，失敗時改用 Stooq／台銀牌告）。Yahoo 為非官方介面，偶爾會失敗；失敗時會沿用上一次價格，不影響其他功能。

## 常見問題

- **手機頁面連不上**：Supabase 免費專案一週沒有活動會暫停，後台按 **Resume project**。持續記帳或 GitHub 排程有在跑就不會暫停。
- **連線錯誤**：確認用 Session pooler 連線字串、密碼正確。
- **`ModuleNotFoundError`**：先執行 `source .venv/bin/activate`。
- **Actions 失敗**：Actions 分頁點進失敗的那次看紅字；最常見是 `DATABASE_URL` secret 沒設或貼錯。
- **Widget 顯示「等待資料」**：GitHub Pages 還沒部署，或 `DATABASE_URL` secret 沒設；手動 Run workflow 一次。
- **想自己練習增刪查改**：`practice/` 有練習版，寫完用 `python check_crud.py` 檢查。

## 理財規劃（08_planning.sql ＋ plan.js）

先在 Supabase SQL Editor 執行 `sql/08_planning.sql`（可重複執行）。手機的「規劃」分頁：

- **總覽**：基本設定（出生年、工作年齡、規劃到幾歲、月薪情境、年終、生活支出、退休需求、勞保勞退、通膨、配置、緊急預備金月數）。顯示每種月薪需要的報酬率和蒙地卡羅成功率（點一列切換情境）、資產路徑、緊急預備金、目標取捨（拿掉／延後 3、5 年）、壓力測試（失業 6 個月、利率 +1%、退休第一年股市 −30%），以及「設為追蹤基準」。
- **目標**：買房、買車等，每個目標自己選「頭期款＋貸款」或「全額付款」；金額填今天的價格。
- **保險**：記錄保單、每年保費、占收入比例、保障檢查。
- **追蹤**：基準的 P10–P90 和每月底實際可投資資產比較。
- **計算機**：年金（PMT/PV/FV）、房貸攤還。

資產頁的「＋ 新增投資」：
- 已經持有（期初）：借 1201/1202、貸 3101 期初淨值。
- 新買進：借 1201/1202（含手續費）、貸付款帳戶。

## 排程（兩個工作流）

| 檔案 | 做什麼 | 什麼時候跑 |
|---|---|---|
| `.github/workflows/prices.yml` | 抓收盤價、更新市值、記評價分錄 | 台北週一～五 14:40、週二～六 06:40 |
| `.github/workflows/site.yml` | 匯入晨報、產生 widget 資料、發布手機頁面 | 推送到 main 時；台北 08:05～23:05 每小時 |

GitHub 的定時排程可能延遲或跳過。要準時可以用 cron-job.org 呼叫：
`POST https://api.github.com/repos/wayne1022-cmyk/my-ledger/actions/workflows/<prices.yml 或 site.yml>/dispatches`，
標頭 `Authorization: Bearer <只開 Actions 讀寫、只限這個 repo 的 fine-grained token>`、`Accept: application/vnd.github+json`，內容 `{"ref":"main"}`。
