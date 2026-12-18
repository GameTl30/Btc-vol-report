# BTC Vol Report (ภาษาไทย)

สร้างรายงาน vol ของ BTC options จากข้อมูลจริง (ไม่มีตัวเลขเดา) ไม่ต้องติดตั้ง library (Python 3.9+ stdlib)

```bash
python -m btcvol                    # Bybit (spot, options, funding) + DVOL จาก Deribit
python -m btcvol --source deribit   # สำรอง: Deribit options/funding + Binance spot
python -m btcvol --qty 1.5          # ขนาด BTC ในตัวอย่าง short put
FRED_API_KEY=xxx python -m btcvol   # เพิ่มวันประกาศ CPI/PPI/NFP/PCE/GDP
python -m unittest                  # tests
```

### Liquidation (Bybit)
Bybit ไม่มี REST ย้อนหลังของ liquidation มีแค่ websocket ที่ส่ง event สด ต้องเก็บเอง:

```bash
pip install websockets
nohup python -m btcvol.liq &        # เขียนลง data/liquidations.jsonl
```

ให้รันอัตโนมัติตอน login บน Windows (ทำครั้งเดียว, เปิด PowerShell ในโฟลเดอร์ repo):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
```

เช็กว่าทำงาน: ไฟล์ `data\liquidations.jsonl` ต้องมีบรรทัดเพิ่มขึ้นเรื่อยๆ / ลบออก: `Unregister-ScheduledTask -TaskName "BTC Liquidation Collector" -Confirm:$false`

รายงานจะรวมยอด 24 ชม. ล่าสุด ถ้าเก็บยังไม่ครบ 24 ชม. (หรือเพิ่ง reconnect) จะบอกว่าเก็บได้กี่ ชม.

> หมายเหตุ: Bybit บล็อก IP บางประเทศ (เช่น US) ถ้าเจอ error ให้ใช้ `--source deribit`

## แหล่งข้อมูล

| ข้อมูล | แหล่ง | ราคา |
|---|---|---|
| ราคา, high/low 24 ชม., volume spot, RV7/RV30, แนวรับ-ต้าน 4H | Bybit `/v5/market/kline` (spot BTCUSDT) | ฟรี |
| Option chain (mark IV, mark price) | Bybit `/v5/market/tickers?category=option` | ฟรี |
| Funding | Bybit `/v5/market/funding/history` (BTCUSDT perp) | ฟรี |
| DVOL (ปัจจุบัน + ย้อนหลัง 1 ปี) | Deribit `get_volatility_index_data` (Bybit ไม่มี DVOL) | ฟรี |
| วันประกาศตัวเลขเศรษฐกิจ | FRED `release/dates` (เวลา 08:30 ET) | ฟรี (ต้องสมัคร key) |
| Liquidation 24 ชม. (เฉพาะ Bybit) | Bybit websocket `allLiquidation.BTCUSDT` — ต้องรัน collector ค้างไว้ ≥ 24 ชม. | ฟรี |
| Liquidation รวมทุกกระดาน | Coinglass API | **เสียเงิน** |
| ปฏิทิน FOMC / วันหยุดตลาดเมกา | ยังไม่ได้ดึง (ใช้แค่ข้ามเสาร์-อาทิตย์) | – |

## วิธีคำนวณ
- **RV**: stdev ของ log return รายวัน (แท่งที่ปิดแล้ว) × √365
- **1 SD ต่อวัน**: RV7 / √365; ช่วงแกว่ง = high/low ของ 24 แท่ง 1H ที่ปิดแล้ว
- **Percentile DVOL**: % ของค่าปิดรายวัน 365 วันที่ต่ำกว่าค่าปัจจุบัน
- **ส่วนต่าง DVOL − RV30**: อันดับเทียบกับทุกวันในรอบปี (RV30 ณ วันนั้น)
- **Delta**: Black-Scholes จาก mark IV (r=0) — คำนวณเองทั้งสองแหล่งให้เหมือนกัน
- **Skew 25Δ**: IV put −25Δ − IV call +25Δ (interpolate); สัญญาใกล้ = expiry ถัดไป, 1 เดือน = expiry ใกล้ 30 วันที่สุด
- **ปีก (wing)**: put ใกล้ −2Δ ของสัญญาใกล้
- **Term structure**: forward vol ระหว่าง expiry ติดกัน √((σ₂²T₂−σ₁²T₁)/(T₂−T₁)) จาก ATM IV, รายงานช่วงที่สูงสุด
- **ระยะ strike (SD)**: |ln(K/S)| / (σ√T) โดย σ = IV และ σ = max(RV7, RV30) ใช้ ~15Δ ของ expiry แรกที่เหลือ ≥ 1 วัน
- **Tail scenario**: ราคาร่วงเท่าวันที่แย่ที่สุดในรอบปี → ขาดทุน = (K − ราคา) × qty − premium
- **แนวรับ/ต้าน 4H**: swing high/low (fractal 2 แท่ง) 30 วันล่าสุด ที่ใกล้ราคาที่สุด

เพื่อการศึกษา ไม่ใช่คำแนะนำการลงทุน
