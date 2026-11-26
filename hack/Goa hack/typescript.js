"use client";

import { useState, useRef, useEffect } from "react";

export default function Home() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [userImageStr, setUserImageStr] = useState<string | null>(null);

  // 1. Handle the file upload
  const handleImageUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      const reader = new FileReader();
      reader.onload = (event) => {
        setUserImageStr(event.target?.result as string);
      };
      reader.readAsDataURL(file);
    }
  };

  // 2. Render the Canvas whenever the image changes
  useEffect(() => {
    if (!userImageStr || !canvasRef.current) return;
    
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    // Load the user's uploaded image
    const userImg = new Image();
    userImg.src = userImageStr;
    
    userImg.onload = () => {
      // Clear previous canvas renders
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      // Math for "object-fit: cover" so the image isn't distorted
      const hRatio = canvas.width / userImg.width;
      const vRatio = canvas.height / userImg.height;
      const ratio = Math.max(hRatio, vRatio);
      const centerShift_x = (canvas.width - userImg.width * ratio) / 2;
      const centerShift_y = (canvas.height - userImg.height * ratio) / 2;

      // Draw user photo
      ctx.drawImage(
        userImg,
        0, 0, userImg.width, userImg.height,
        centerShift_x, centerShift_y, userImg.width * ratio, userImg.height * ratio
      );

      // Draw the HH Goa overlay frame on top
      const frameImg = new Image();
      frameImg.src = "/frame.png"; 
      frameImg.onload = () => {
        ctx.drawImage(frameImg, 0, 0, canvas.width, canvas.height);
      };
    };
  }, [userImageStr]);

  return (
    <main className="min-h-screen flex flex-col items-center justify-center p-4 bg-gray-50 text-gray-900">
      <div className="w-full max-w-md bg-white rounded-xl shadow-lg p-6 flex flex-col items-center">
        <h1 className="text-2xl font-bold text-center mb-2">HH Goa 2026 Generator</h1>
        <p className="text-sm text-gray-500 text-center mb-6">
          Upload a photo to generate your #FrameInGoa badge.
        </p>

        {/* Upload Input */}
        <input 
          type="file" 
          accept="image/png, image/jpeg, image/heic" 
          onChange={handleImageUpload}
          className="mb-6 block w-full text-sm text-gray-500 file:mr-4 file:py-2 file:px-4 file:rounded-md file:border-0 file:text-sm file:font-semibold file:bg-blue-50 file:text-blue-700 hover:file:bg-blue-100 cursor-pointer"
        />

        {/* HTML5 Canvas (Hidden if no image is uploaded yet) */}
        <canvas
          ref={canvasRef}
          width={1080}
          height={1080}
          className={`w-full max-w-[300px] h-auto rounded-lg shadow-md mb-6 ${!userImageStr ? 'hidden' : 'block'}`}
        />
      </div>
    </main>
  );
}