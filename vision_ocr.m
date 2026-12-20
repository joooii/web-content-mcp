#import <Foundation/Foundation.h>
#import <Vision/Vision.h>
#import <ImageIO/ImageIO.h>

int main(void) {
    @autoreleasepool {
        NSData *data = [[NSFileHandle fileHandleWithStandardInput] readDataToEndOfFile];
        NSDictionary *options = @{(id)kCGImageSourceShouldCache: @NO};
        CGImageSourceRef src = CGImageSourceCreateWithData((__bridge CFDataRef)data, (__bridge CFDictionaryRef)options);
        if (!src || CGImageSourceGetCount(src) != 1) return 2;
        NSString *type = (__bridge NSString *)CGImageSourceGetType(src);
        if (![@[@"public.jpeg", @"public.png", @"org.webmproject.webp"] containsObject:type]) return 2;
        NSDictionary *meta = CFBridgingRelease(CGImageSourceCopyPropertiesAtIndex(src, 0, (__bridge CFDictionaryRef)options));
        long long w = [meta[(id)kCGImagePropertyPixelWidth] longLongValue];
        long long h = [meta[(id)kCGImagePropertyPixelHeight] longLongValue];
        if (w <= 0 || h <= 0 || w > 16000 || h > 16000 || w*h > (h >= 2*w ? 20000000 : 12000000)) return 3;
        VNRecognizeTextRequest *request = [VNRecognizeTextRequest new];
        request.recognitionLevel = VNRequestTextRecognitionLevelAccurate;
        NSArray *languages = [request supportedRecognitionLanguagesAndReturnError:NULL];
        if (![languages containsObject:@"ko-KR"] || ![languages containsObject:@"en-US"]) return 4;
        request.recognitionLanguages = @[@"ko-KR", @"en-US"];
        CGImageRef image = CGImageSourceCreateImageAtIndex(src, 0, (__bridge CFDictionaryRef)options);
        if (!image) return 2;
        for (long long y = 0; y < h; y += 1900) {
            @autoreleasepool {
                CGImageRef tile = CGImageCreateWithImageInRect(image, CGRectMake(0, y, w, MIN(2000, h-y)));
                if (!tile) return 5;
                VNImageRequestHandler *handler = [[VNImageRequestHandler alloc] initWithCGImage:tile options:@{}];
                CGImageRelease(tile);
                if (![handler performRequests:@[request] error:NULL]) return 5;
                for (VNRecognizedTextObservation *line in request.results) {
                    NSString *text = [line topCandidates:1].firstObject.string;
                    if (text) puts(text.UTF8String);
                }
            }
            if (y + 2000 >= h) break;
        }
        CGImageRelease(image);
        CFRelease(src);
    }
    return 0;
}
