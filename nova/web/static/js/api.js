/**
 * NOVA 공통 HTTP 유틸리티.
 *
 * API 호출 방식이나 공통 오류 처리를 바꾸고 싶다면 이 파일을 수정합니다.
 */

export async function apiJson(path, options = {}) {
  const response = await fetch(path, options);
  const raw = await response.text();

  let data = {};
  if (raw) {
    try {
      data = JSON.parse(raw);
    } catch (_) {
      throw new Error(
        response.ok
          ? "서버 응답 형식 오류"
          : `서버 오류 (${response.status})`,
      );
    }
  }

  if (!response.ok) {
    throw new Error(
      data.detail || `요청 실패 (${response.status})`,
    );
  }

  return data;
}

export function jsonOptions(method, body) {
  return {
    method,
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body),
  };
}
