/*
  꽃밥순자 상품 데이터 관리
  Flask API + SQLite 연동
*/

let PRODUCTS = [];

/*
  서버에서 상품 목록 가져오기
*/
async function loadProducts() {
  const response = await fetch("/api/products", {
    cache: "no-store"
  });

  if (!response.ok) {
    throw new Error("상품 정보를 불러오지 못했습니다.");
  }

  const data = await response.json();

  PRODUCTS = data.map(product => ({
    id: Number(product.id),
    name: product.name,
    category: product.category,
    price: Number(product.price),
    stock: Number(product.stock),
    status: product.status,
    description: product.description || "",
    image: product.image || "",
    detailImages: product.detailImages || [],
    emoji: "🌷",
    badge: "HANDMADE"
  }));

  return PRODUCTS;
}