# Smart Expense Tracker — v0.4.2

Ứng dụng demo một người dùng, dựa trên notebook Google Cloud Vision trong project `aidtnp-w10`. Dùng Cloud Natural Language V2 để phân loại, không dùng Firestore, Vertex AI, GPU, Dockerfile hoặc yêu cầu tăng quota. Cloud Run source deploy vẫn build container tự động qua Cloud Build và Artifact Registry.

## 1. Chạy local

```bash
pip install -r requirements.txt
cp .env.example .env  # chỉ nếu chưa có .env; không ghi đè cấu hình cũ
uvicorn main:app --reload
```

Mở http://127.0.0.1:8000. Mặc định `.env.example` dùng bucket thật đã tạo. Đổi `DATA_BACKEND=local` nếu muốn dùng local. `DATA_BACKEND=local` dùng SQLite và thư mục `data/` như v0.1. Nếu đang có dữ liệu local, giữ nguyên thư mục `data/` và file `.env` khi nâng cấp. Không tự động chuyển dữ liệu cũ sang cloud. OCR luôn gọi Cloud Vision thật, kể cả chế độ local.

```bash
gcloud config set project aidtnp-w10
gcloud auth application-default login
gcloud auth application-default set-quota-project aidtnp-w10
```

Kiểm tra Billing, Vision API, Natural Language API và quyền IAM. Lệnh set-quota-project chỉ chọn project chịu phí/API usage, không xin tăng quota. Không lưu credentials hoặc service account key trong repo.

## 2. Cloud Storage — một bucket cho ảnh và ledger

Cloud Storage là object storage, không phải database giao dịch. Phù hợp demo nhỏ, một người dùng. Mỗi giao dịch là một JSON riêng để không phải ghi đè toàn bộ ledger khi thêm/sửa/xóa. Ghi mới, sửa và xóa ledger dùng generation preconditions. Hai object (ảnh và JSON) không có transaction chung; nếu ghi lỗi có thể còn ảnh mồ côi. Dashboard liệt kê và đọc từng JSON, không tối ưu cho dữ liệu lớn. Upload lại cùng ảnh có thể tạo giao dịch trùng; có thể xóa bản ghi trùng ở Transactions.

1. Mở https://console.cloud.google.com/storage/browser?project=aidtnp-w10
2. Sử dụng bucket đã tạo `smart-expense-tracker-bucket`. Kiểm tra region, Standard, Uniform bucket-level access, Public access prevention enforced. Giữ bucket riêng tư. Cân nhắc retention/soft delete theo chính sách và chi phí; xóa trong ứng dụng không đảm bảo xóa vật lý tức thì nếu bucket giữ bản sao.
3. Bật Cloud Storage API nếu cần. Cấp cho tài khoản local và runtime service account quyền đọc, liệt kê, tạo, cập nhật/xóa object trong bucket (ví dụ `roles/storage.objectUser` ở phạm vi bucket). Cần quyền gọi Vision và service usage phù hợp.
4. Sửa `.env`:

```ini
GOOGLE_CLOUD_PROJECT=aidtnp-w10
DATA_BACKEND=gcp
GCS_BUCKET=smart-expense-tracker-bucket
NLP_ENABLED=true
NLP_MIN_CONFIDENCE=0.55
DEMO_PASSWORD=
```

5. Restart Uvicorn, upload ảnh hợp lệ. Kiểm tra bucket có `receipts/<uuid>.jpg` hoặc `.png` và `expenses/<uuid>.json`. Không cần tạo thư mục trước. Kiểm tra chỉnh sửa, xem ảnh, xóa rồi mở lại dashboard.

## 3. Luồng chức năng

- Chọn ảnh hoặc kéo/thả; thiết bị hỗ trợ có thể mở camera bằng input capture (trình duyệt có thể mở file picker; chỉ JPEG/PNG, tối đa 8 MB).
- Tự gọi OCR khi chọn ảnh. Parser trích xuất vendor, date, total và currency. Cloud NLP V2 phân loại nội dung OCR, mapping sang danh mục chi tiêu; weighted keywords là fallback khi API lỗi, không có category phù hợp hoặc kết quả không đáng tin cậy.
- Auto-save mặc định bật trên giao diện. Nếu đủ vendor, date, total, currency hợp lệ, tổng > 0 và category khác Others thì tự ghi ledger. Không đủ trường hoặc Others thì chỉnh sửa và lưu tay. Có thể tắt auto-save trước khi chọn ảnh. Kết quả hợp lệ vẫn có thể sai, người dùng cần kiểm tra.
- Sau auto-save, nút Update saved expense chỉnh sửa chính bản ghi đã lưu, không thêm bản ghi nữa.
- Dashboard thống kê tổng, số giao dịch, danh mục và xu hướng tháng/ngày theo từng loại tiền; không cộng chéo đơn vị và không quy đổi tỷ giá. Transactions lọc, xem ảnh qua API, sửa và xóa. Không công khai bucket.
- API: GET /api/expenses, POST /api/parse (multipart `file`, `auto_save`), POST /api/expenses (multipart `payload`, `file` tùy chọn), PUT/DELETE /api/expenses/{id}, GET /api/expenses/{id}/receipt.

## 4. Deploy Cloud Run (sau khi kiểm thử bucket thật)

Xem **DEPLOY.md** để có đầy đủ lệnh thiết lập IAM, Secret Manager và triển khai.

Cần Billing, Cloud Run, Cloud Build, Artifact Registry, quyền service account. Tạo runtime service account với quyền tối thiểu trên bucket và Vision. Thiết lập mật khẩu demo bằng Secret Manager (runtime SA cần quyền đọc đúng secret). Mẫu lệnh; thay các giá trị placeholder:

```bash
gcloud run deploy smart-expense-tracker \
  --source . --project aidtnp-w10 --region asia-southeast1 \
  --service-account RUNTIME_SA_EMAIL \
  --allow-unauthenticated --cpu 1 --memory 1Gi --min-instances 0 --max-instances 1 \
  --set-env-vars GOOGLE_CLOUD_PROJECT=aidtnp-w10,DATA_BACKEND=gcp,GCS_BUCKET=smart-expense-tracker-bucket,NLP_ENABLED=true,NLP_MIN_CONFIDENCE=0.55 \
  --set-secrets DEMO_PASSWORD=smart-expense-demo-password:latest
```

Public HTTPS URL, nghiệp vụ bảo vệ bằng HTTP Basic (username `demo`, mật khẩu secret). Không phải hệ thống đa người dùng. Mọi request ghi API khi có mật khẩu cần header `X-Smart-Expense: 1` (frontend tự gửi). Cloud Run không khởi động nếu thiếu mật khẩu hoặc backend không phải GCP. Đặt Budget cảnh báo; các dịch vụ vẫn có quota và có thể phát sinh phí.

## 5. Kiểm thử và giới hạn

```bash
python -m unittest discover -s tests -v
```

Cần `httpx` để chạy test API: `pip install httpx` nếu chưa có. Test sử dụng OCR mock và SQLite tạm, không gọi Vision, NLP hay bucket thật. Kiểm thử GCP và đánh giá độ chính xác hóa đơn thực tế vẫn cần làm. Parser đa tiền tệ dựa trên quy tắc, classification Cloud NLP và fallback có thể sai. Dashboard chỉ phù hợp dataset nhỏ. Không tự migrate từ Firestore/SQLite sang GCS.

Tài liệu: https://docs.cloud.google.com/storage/docs/request-preconditions ; https://docs.cloud.google.com/run/docs/quickstarts/build-and-deploy/deploy-python-fastapi-service

## 6. Multi-currency và Natural Language

- Bật Natural Language API: https://console.cloud.google.com/apis/library/language.googleapis.com?project=aidtnp-w10 . Cùng ADC như Vision, không cần endpoint ML riêng. API V2 có thể trả best-effort cho ngôn ngữ không hỗ trợ; chỉ nhận kết quả dạng này khi fallback độc lập đồng ý. Ngưỡng 0.55 là tham số demo, chưa được hiệu chỉnh. Có thể đặt `NLP_ENABLED=false` để so sánh baseline.
- API trả `classification` gồm source, confidence (nếu dùng Cloud NLP), language và categories khi có phản hồi. Giao diện Upload có phần Classification details. Không dùng sentiment.
- Tiền được lưu bằng mã ISO và số thập phân Decimal (JSON string để tránh lỗi làm tròn). Bản ghi v0.2 có số nguyên VND vẫn đọc được. Nhận diện các mã phổ biến, ký hiệu rõ ràng (€, ₫, £, S$...) và phân cách nhóm/thập phân. Nếu `$`, `¥` hoặc `kr` không có ngữ cảnh mã tiền rõ ràng thì currency=null, không tự lưu. Người dùng nhập mã ISO trực tiếp bằng text và sửa tổng tiền nếu cần (không có danh sách chọn). Không có VND mặc định.
- Ngày quốc tế dạng số nếu không xác định được thứ tự ngày/tháng sẽ để null (hóa đơn VND hoặc nhãn ngày tiếng Việt dùng day-first). Có hỗ trợ ngày ISO, tháng tiếng Anh và một số nhãn tổng tiền quốc tế, không phải parser đa ngôn ngữ hoàn chỉnh.
- Dữ liệu local không được tự chuyển lên bucket. Nếu giữ `.env` từ phiên bản cũ, cập nhật `DATA_BACKEND=gcp`, `GCS_BUCKET=smart-expense-tracker-bucket`, `NLP_ENABLED=true`.
- Tham khảo: https://docs.cloud.google.com/natural-language/docs/reference/rest/v2/documents/classifyText ; https://docs.cloud.google.com/natural-language/docs/languages ; https://docs.cloud.google.com/natural-language/docs/categories .

## 7. Chẩn đoán frontend và bucket (v0.3.2)

- Chạy từ thư mục chứa `main.py` của bản mới; log khởi động in version, đường dẫn root, `.env`, backend và bucket. Các file HTML/JS được phục vụ với `no-store`.
- `.env` được đọc theo đường dẫn tuyệt đối của project; biến môi trường đã export có ưu tiên. Mặc định nếu không có cấu hình, dùng GCP và bucket đã chỉ định; `DATA_BACKEND=local` vẫn được tôn trọng. Kiểm tra dòng Storage trên giao diện hoặc `/api/status` (thực hiện list request thật, không kiểm tra quyền ghi).
- Kiểm tra quyền đọc/liệt kê: `python check_storage.py`. Kiểm tra tạo/đọc/sửa/xóa object thử nghiệm: `python check_storage.py --write`. Lệnh thứ hai tạo một JSON tạm dưới `_diagnostics/` và cố gắng dọn nó; soft delete/retention có thể giữ bản sao. Không tạo giao dịch thật.
- Nếu `.env` cũ dùng local, đổi `DATA_BACKEND=gcp` và `GCS_BUCKET=smart-expense-tracker-bucket`, restart Uvicorn. Không tự chuyển dữ liệu SQLite lên bucket.
- 403: kiểm tra tài khoản ADC và quyền Storage Object User ở phạm vi bucket; không mở public bucket.


## 8. Auto-rotation (v0.4.1)

- EXIF orientation được chuẩn hóa bằng Pillow trước OCR (kể cả hướng mirror do camera).
- Cloud Vision word bounding boxes cung cấp hướng đọc tự nhiên. Backend bỏ phiếu theo hướng cạnh trên/dưới của từ, chỉ xoay 90/180/270 độ khi ít nhất 3 từ và >=70% trọng số đồng thuận. Không suy đoán dựa trên tỷ lệ chiều rộng/chiều cao.
- Ảnh đúng hướng chỉ cần một lần gọi Vision; khi xoay từ OCR, gọi thêm một lần để cải thiện thứ tự văn bản. Nếu lượt thứ hai lỗi hoặc không có chữ, giữ text lượt đầu. Có thể phát sinh chi phí OCR bổ sung.
- Preview và ảnh lưu bucket là ảnh đã chỉnh hướng. Nếu manual review, frontend gửi ảnh đã sửa khi lưu. Không ghi đè ảnh các giao dịch cũ. Hướng không chắc chắn sẽ giữ nguyên; không deskew góc nhỏ, không sửa phối cảnh, không bảo đảm mọi hóa đơn đều xoay đúng.
- API parse bổ sung orientation và corrected_image (base64, chỉ có khi ảnh đổi). Test dùng bounding box mô phỏng, chưa gọi Vision thật.

## v0.4.1 — Auto crop và lọc nhiễu

- `backend/preprocessing.py`: dò đường viền giấy bằng OpenCV (Canny, Otsu, contour), crop hình chữ nhật có lề và kiểm tra chứa toàn bộ word bounding box từ Vision. Không crop khi đường viền không rõ hoặc có chữ bên ngoài vùng nhận diện. Không hiệu chỉnh phối cảnh.
- Lọc nhiễu nhẹ trên kênh độ sáng bằng bilateral filter; chỉ xử lý khi mẫu ảnh có nhiễu rõ. Median thay thế điểm nhiễu xung ở vùng phẳng nếu cần. Bỏ qua lọc nhiễu với ảnh trên 8 MP để giới hạn bộ nhớ.
- Kết hợp xoay, crop, lọc nhiễu trong tối đa hai lượt Vision OCR. Nếu kết quả OCR sau crop/lọc nhiễu bị mất token số hoặc không giữ được ít nhất 85% token ban đầu, quay về ảnh đã chỉnh hướng và OCR cũ. Đây là heuristic an toàn, không đảm bảo OCR chính xác.
- Preview và object `receipts/` lưu ảnh đã xử lý được chấp nhận. `PREPROCESS_ENABLED=false` tắt crop và denoise nhưng giữ auto rotation. Mặc định bật.
- Không đổi database JSON, bucket, IAM, hoặc Cloud NLP. Không lưu thêm bản gốc nếu ảnh đã xử lý được chấp nhận, tương tự cơ chế xoay ở v0.4.0.
- Tests dùng ảnh tổng hợp và phản hồi Vision giả lập; cần thử hóa đơn thật trước khi chuyển traffic. Không dùng model mới, GPU hoặc Dockerfile.

## v0.4.2 — Currency text input

Currency is automatically populated from the receipt parser in the upload form, editable as a plain three-letter ISO currency text field without a dropdown or datalist. Unknown currency stays blank and requires manual entry before saving. The transaction edit form uses the same plain text field; dashboard currency filters remain unchanged.
