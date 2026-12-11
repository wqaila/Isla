// WiFi 连接诊断:打印 WiFi.status() 与断开原因码(区分密码错/认证失败/找不到 AP)
// reason 常见值:15=4WAY_HANDSHAKE_TIMEOUT(密码错) 201=NO_AP_FOUND 8=ASSOC_FAIL 205=CONNECTION_FAIL
#include <WiFi.h>

static const char *SSID = "432";
static const char *PASS = "88888888";

void onEvent(WiFiEvent_t ev, WiFiEventInfo_t info) {
  if (ev == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    Serial.printf("[EV] STA disconnected, reason=%d\n", info.wifi_sta_disconnected.reason);
  } else if (ev == ARDUINO_EVENT_WIFI_STA_CONNECTED) {
    Serial.println("[EV] STA connected (L2)");
  } else if (ev == ARDUINO_EVENT_WIFI_STA_GOT_IP) {
    Serial.printf("[EV] GOT IP %s\n", WiFi.localIP().toString().c_str());
  }
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println("\n=== WiFi connect diag ===");
  WiFi.onEvent(onEvent);
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true);
  delay(300);
}

void loop() {
  Serial.printf("begin(%s)...\n", SSID);
  WiFi.begin(SSID, PASS);
  unsigned long t0 = millis();
  while (millis() - t0 < 15000) {
    delay(500);
    Serial.printf("  status=%d t=%lus\n", (int)WiFi.status(), (millis() - t0) / 1000);
    if (WiFi.status() == WL_CONNECTED) {
      Serial.printf(">>> CONNECTED ip=%s rssi=%d\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
      delay(3000);
      break;
    }
  }
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println(">>> FAILED this round, retry in 3s");
  }
  WiFi.disconnect(true);
  delay(3000);
}
