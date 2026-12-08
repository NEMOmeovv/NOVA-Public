/**
 * 로그인/최초 Owner 생성 화면.
 * DOM 처리만 담당하며 실제 인증은 /auth/* Controller가 처리합니다.
 */

import {apiJson, jsonOptions} from "./api.js";

let setupRequired = false;

const form = document.getElementById("form");
const description = document.getElementById("description");
const confirmBox = document.getElementById("confirmBox");
const submitButton = document.getElementById("submit");
const errorBox = document.getElementById("error");


async function initializeAuthPage() {
  try {
    const status = await apiJson("/auth/status");

    if (status.logged_in) {
      location.href = "/";
      return;
    }

    setupRequired = status.setup_required;
    description.textContent = setupRequired
      ? "최초 Owner 계정을 생성하십시오."
      : "로그인이 필요합니다.";

    confirmBox.classList.toggle("hidden", !setupRequired);
    submitButton.textContent = setupRequired ? "계정 생성" : "로그인";
    form.classList.remove("hidden");
  } catch (error) {
    errorBox.textContent = error.message;
  }
}


form.addEventListener("submit", async (event) => {
  event.preventDefault();

  const username = document.getElementById("username").value.trim();
  const password = document.getElementById("password").value;
  const confirm = document.getElementById("confirm").value;

  errorBox.textContent = "";

  if (setupRequired && password !== confirm) {
    errorBox.textContent = "비밀번호가 일치하지 않습니다.";
    return;
  }

  const path = setupRequired ? "/auth/signup" : "/auth/login";

  try {
    await apiJson(
      path,
      jsonOptions("POST", {username, password}),
    );
    location.href = "/";
  } catch (error) {
    errorBox.textContent = error.message;
  }
});


initializeAuthPage();
