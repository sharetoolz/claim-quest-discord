document.addEventListener('DOMContentLoaded', () => {
    const btn = document.getElementById('get-token-btn');
    const statusDiv = document.getElementById('status');

    function showStatus(message, type = 'warning') {
        statusDiv.textContent = message;
        statusDiv.className = type;
    }

    btn.addEventListener('click', async () => {
        showStatus('Đang quét...', 'warning');
        
        try {
            // Lấy tab đang active
            let [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
            
            // Cần ở trang Discord mới chạy
            if (!tab.url.includes("discord.com")) {
                showStatus('Lỗi: Bạn phải đang mở trang web Discord (discord.com/app) mới lấy được token!', 'error');
                return;
            }

            // Chạy file inject.js vào tab hiện tại
            chrome.scripting.executeScript({
                target: { tabId: tab.id },
                files: ['inject.js']
            }, (results) => {
                if (chrome.runtime.lastError) {
                    showStatus('Lỗi khi chạy script: ' + chrome.runtime.lastError.message, 'error');
                    return;
                }

                if (results && results[0]) {
                    const token = results[0].result;
                    if (token) {
                        // Copy vào clipboard extension trước, dự phòng tab khong cho phép copy
                        navigator.clipboard.writeText(token).then(() => {
                           showStatus('Đã copy Token vào Clipboard! Bạn có thể dán (Ctrl+V) vào tool.', 'success'); 
                        }).catch(err => {
                           showStatus('Lấy được token nhưng không copy được tự động. Token: ' + token.substring(0, 10) + '...', 'warning');
                        });
                    } else {
                        showStatus('Không tìm thấy token. Hãy thử F5 reload lại trang Discord và chờ 5 giây rồi thử lại.', 'error');
                    }
                }
            });
        } catch (error) {
             showStatus('Lỗi hệ thống: ' + error.message, 'error');
        }
    });
});
