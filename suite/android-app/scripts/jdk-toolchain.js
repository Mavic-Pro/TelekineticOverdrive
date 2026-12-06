// Dopo npm install: @capacitor/filesystem chiede a Gradle un JDK 21 preciso ("jvmToolchain(21)") e Gradle non accetta
// un JDK più recente al suo posto. Lo sostituisco con jvmTarget 21: il bytecode è lo stesso, ma si compila con qualunque
// JDK dal 21 in su (qui il JDK 22), senza installarne un secondo. Non tocca nient'altro.
const fs = require('fs');
const path = require('path');
const file = path.join(__dirname, '..', 'node_modules', '@capacitor', 'filesystem', 'android', 'build.gradle');
if (fs.existsSync(file)) {
  const s = fs.readFileSync(file, 'utf8');
  const out = s.replace(/jvmToolchain\(21\)/, 'compilerOptions { jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_21 }');
  if (out !== s) { fs.writeFileSync(file, out); console.log('jdk-toolchain: @capacitor/filesystem compila con il JDK in uso (bytecode Java 21)'); }
}
