// 多 SSID 连接诊断:依次尝试 432 / 431(同密码),打印状态与拿到的 IP
#include <WiFi.h>

struct Target { const char *ssid; const char *pass; };
static const Target TARGETS[] = {
  {"432", "88888888"},
  {"431", "88888888"},
};

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println("\n=== multi-SSID diag ===");
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true);
  delay(300);
}

void loop() {
  for (auto &t : TARGETS) {
    Serial.printf("\n--- try %s ---\n", t.ssid);
    WiFi.begin(t.ssid, t.pass);
    unsigned long t0 = millis();
    while (millis() - t0 < 12000) {
      delay(500);
      int st = (int)WiFi.status();
      if (st == WL_CONNECTED) break;
      Serial.printf("  status=%d\n", st);
    }
    if (WiFi.status() == WL_CONNECTED) {
      Serial.printf(">>> %s CONNECTED ip=%s gw=%s rssi=%d\n",
                    t.ssid, WiFi.localIP().toString().c_str(),
                    WiFi.gatewayIP().toString().c_str(), WiFi.RSSI());
    } else {
      Serial.printf(">>> %s FAILED (status=%d)\n", t.ssid, (int)WiFi.status());
    }
    WiFi.disconnect(true);
    delay(1000);
  }
  Serial.println("=== round done ===");
  delay(5000);
}
