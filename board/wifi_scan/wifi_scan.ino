// WiFi 扫描诊断:列出周围 2.4GHz 网络与 RSSI,用于排查板子连不上 WiFi
// 用法:arduino-cli compile/upload 到板子,串口看输出(115200)
#include <WiFi.h>

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println("\n=== WiFi scan diag ===");
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true);
  delay(300);
}

void loop() {
  int n = WiFi.scanNetworks();
  Serial.printf("scan: %d networks\n", n);
  bool found = false;
  for (int i = 0; i < n; i++) {
    String ssid = WiFi.SSID(i);
    Serial.printf("  %-24s  RSSI=%4d  ch=%2d  enc=%d\n",
                  ssid.c_str(), WiFi.RSSI(i), WiFi.channel(i), (int)WiFi.encryptionType(i));
    if (ssid == "432") found = true;
  }
  Serial.println(found ? ">>> SSID 432 VISIBLE" : ">>> SSID 432 NOT FOUND");
  Serial.println("---");
  delay(5000);
}
